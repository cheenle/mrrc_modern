"""盒子自更新（`box_update` + 清单的 `box` 段）：给没有 SSH 能力的用户准备的那条路。

用户只有 `/settings` 一页；所以升级必须是「点一次 → 下载 → 校验 → 覆盖 → 重启」，
而且**失败要能自己退回去**。这里测的都是那条链路上会出错的地方：包不完整、
包里有越界路径、覆盖时把 venv/配置一起冲掉、重启后没起来却没人回滚。
"""
from __future__ import annotations

import io
import json
import os
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import box_update
import upgrade_core


def _tree(root: Path, files: dict) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        # newline="\n": 这台机器可能是 Windows（构建门禁在 VM 上跑全量套件），
        # 默认的文本模式会把 \n 翻成 \r\n，回滚包里的字节就与断言不符 ——
        # 而盒子上是 Linux，它看到的永远是 LF。
        path.write_text(content, encoding="utf-8", newline="\n")
    return root


def _targz(src: Path, dest: Path, *, prefix: str = "") -> Path:
    with tarfile.open(dest, "w:gz") as archive:
        for path in sorted(src.rglob("*")):
            arcname = str(path.relative_to(src))
            if prefix:
                arcname = f"{prefix}/{arcname}"
            archive.add(path, arcname=arcname)
    return dest


class ManifestTests(unittest.TestCase):
    BASE = {
        "latest": "1.28.2",
        "installer": {"version": "1.28.2", "url": "https://x/y.exe",
                      "sha256": "a" * 64, "size": 10},
    }

    def test_a_box_section_is_parsed(self):
        data = dict(self.BASE, box={"version": "1.28.2",
                                    "url": "https://x/tree.tar.gz",
                                    "sha256": "b" * 64, "size": 1234})
        parsed = upgrade_core.parse_manifest(data)
        self.assertEqual(parsed["box"]["size"], 1234)
        self.assertEqual(parsed["box"]["sha256"], "b" * 64)

    def test_a_manifest_without_one_still_parses(self):
        self.assertIsNone(upgrade_core.parse_manifest(self.BASE)["box"])

    def test_a_box_version_may_be_ahead_of_the_installer(self):
        """两条线各自编号：盒子镜像比桌面安装包新是**正常**状态。

        2026-10-19：Windows 构建机不存在，桌面线停在 1.28.1，而盒子镜像已经到
        1.28.3。旧规则要求 `box.version == latest`，于是盒子页面只能写「已是最新」
        ——那句话对用户是假的。盒子线的版本由 `box.version` 说了算。
        """
        data = dict(self.BASE, box={"version": "1.28.3", "url": "https://x/t.sql.gz",
                                    "sha256": "b" * 64, "size": 1})
        parsed = upgrade_core.parse_manifest(data)
        self.assertEqual(parsed["latest"], "1.28.2")      # 桌面线不动（BASE 是 1.28.2）
        self.assertEqual(parsed["box"]["version"], "1.28.3")
        self.assertTrue(upgrade_core.check_box("1.28.1", parsed)["available"])
        self.assertFalse(upgrade_core.check_box("1.28.3", parsed)["available"])

    def test_a_box_version_that_is_not_a_version_is_refused(self):
        # `v1.28.3` 是允许的（`parse_version` 接受前导 v），所以不放进来。
        for bad in ("latest", "", "1.28", "1.28.x", "2026-10-19"):
            with self.subTest(version=bad):
                data = dict(self.BASE, box={"version": bad, "url": "https://x/t.sql.gz",
                                            "sha256": "b" * 64, "size": 1})
                with self.assertRaises(upgrade_core.ManifestError):
                    upgrade_core.parse_manifest(data)

    def test_box_notes_win_over_the_desktop_notes(self):
        """盒子页面上不该贴桌面版的更新说明。"""
        data = dict(self.BASE, notes="桌面版说明",
                    box={"version": "1.28.3", "url": "https://x/t.gz",
                         "sha256": "b" * 64, "size": 1, "notes": "盒子版说明"})
        parsed = upgrade_core.parse_manifest(data)
        self.assertEqual(upgrade_core.check_box("1.28.1", parsed)["notes"], "盒子版说明")

    def test_box_line_is_read_from_the_new_key(self):
        """`boxLine` 而不是 `box`：已经在现场的盒子必须能继续解析这份清单。

        1.28.1/1.28.2 的解析器要求 `box.version == latest`，它们读到更靠前的 `box`
        会抛错、页面变成「检查失败」；未知键则被安静忽略。所以镜像线走在 `boxLine`
        上，旧盒子照旧读到"没有盒子的更新包"，至少不会炸。
        """
        data = dict(self.BASE, boxLine={"version": "1.28.3",
                                        "url": "https://x/tree.tar.gz",
                                        "sha256": "c" * 64, "size": 77})
        parsed = upgrade_core.parse_manifest(data)
        self.assertEqual(parsed["box"]["version"], "1.28.3")
        self.assertEqual(parsed["box"]["size"], 77)
        self.assertEqual(parsed["latest"], "1.28.2")

    def test_an_old_manifest_with_a_box_section_still_parses(self):
        """旧清单里的 `box` 继续认，不用两边同时改。"""
        data = dict(self.BASE, box={"version": "1.28.2",
                                    "url": "https://x/tree.tar.gz",
                                    "sha256": "d" * 64, "size": 9})
        parsed = upgrade_core.parse_manifest(data)
        self.assertEqual(parsed["box"]["version"], "1.28.2")

    def test_box_line_wins_over_the_old_key(self):
        data = dict(self.BASE,
                    box={"version": "1.0.0", "url": "https://x/old.gz",
                         "sha256": "d" * 64, "size": 1},
                    boxLine={"version": "1.28.3", "url": "https://x/new.gz",
                             "sha256": "c" * 64, "size": 2})
        parsed = upgrade_core.parse_manifest(data)
        self.assertEqual(parsed["box"]["version"], "1.28.3")
        self.assertEqual(parsed["box"]["url"], "https://x/new.gz")

    def test_a_plain_http_box_url_is_refused(self):
        data = dict(self.BASE, box={"version": "1.28.2", "url": "http://x/t.sql.gz",
                                    "sha256": "b" * 64, "size": 1})
        with self.assertRaises(upgrade_core.ManifestError):
            upgrade_core.parse_manifest(data)

    def test_check_box_compares_versions(self):
        manifest = upgrade_core.parse_manifest(
            dict(self.BASE, box={"version": "1.28.2", "url": "https://x/t.gz",
                                 "sha256": "b" * 64, "size": 1}))
        self.assertTrue(upgrade_core.check_box("1.28.1", manifest)["available"])
        self.assertFalse(upgrade_core.check_box("1.28.2", manifest)["available"])
        self.assertFalse(upgrade_core.check_box("1.28.9", manifest)["available"])

    def test_check_box_without_a_package_says_so(self):
        result = upgrade_core.check_box("1.28.1", upgrade_core.parse_manifest(self.BASE))
        self.assertFalse(result["available"])
        self.assertIn("没有盒子的更新包", result["reason"])

    # ── 热修（box.patch）：只含改动文件的小包 ─────────────────────────
    # 整包 18 MB，一台在客户家里的盒子拉它要十几分钟（2026-10-26 实测 5 分钟
    # 3.8 MB）。一次修复往往只动两三个文件，于是清单可以额外带一个 `patch` 段。

    PATCH_BOX = {
        "version": "1.28.9", "url": "https://x/full-1.28.9.tar.gz",
        "sha256": "b" * 64, "size": 18673619, "fixpack": "FP5",
        "patch": {
            "version": "1.28.9", "requires": "1.28.8",
            "url": "https://x/patch-1.28.9.tar.gz", "sha256": "c" * 64,
            "size": 231352,
        },
    }

    def _patch_manifest(self):
        return upgrade_core.parse_manifest(dict(self.BASE, box=dict(self.PATCH_BOX)))

    def test_patch_is_chosen_when_the_installed_version_meets_requires(self):
        plan = upgrade_core.check_box("1.28.8", self._patch_manifest())
        self.assertTrue(plan["available"])
        self.assertTrue(plan.get("patch"))
        self.assertEqual(plan["url"], "https://x/patch-1.28.9.tar.gz")
        self.assertEqual(plan["size"], 231352)
        self.assertEqual(plan["requires"], "1.28.8")
        self.assertEqual(plan["latest"], "1.28.9")

    def test_patch_is_refused_below_requires_and_the_full_package_is_used(self):
        """A 1.28.1 box eating a 2-file patch would stamp itself 1.28.9 while
        still missing 1.28.2–8.  The full package is the only safe answer."""
        plan = upgrade_core.check_box("1.28.1", self._patch_manifest())
        self.assertTrue(plan["available"])
        self.assertFalse(plan.get("patch"))
        self.assertEqual(plan["url"], "https://x/full-1.28.9.tar.gz")

    def test_patch_is_not_offered_once_the_installed_version_reaches_it(self):
        plan = upgrade_core.check_box("1.28.9", self._patch_manifest())
        self.assertFalse(plan["available"])

    def test_a_patch_without_requires_is_refused_at_parse_time(self):
        """宁拒读也不错跑：热修要被覆盖到客户盒子上，缺 `requires` 就没有版本门槛，
        一个 1.28.1 的盒子会吃下只有两个文件的包并把自己写成 1.28.9。"""
        box = dict(self.PATCH_BOX)
        box["patch"] = {k: v for k, v in box["patch"].items() if k != "requires"}
        with self.assertRaises(upgrade_core.ManifestError):
            upgrade_core.parse_manifest(dict(self.BASE, box=box))

    def test_a_patch_whose_requires_is_not_older_than_itself_is_refused(self):
        """`requires >= version` 的补丁永远选不中，写在清单里就是一份假承诺。"""
        box = dict(self.PATCH_BOX)
        box["patch"] = dict(box["patch"], requires="1.28.9")
        with self.assertRaises(upgrade_core.ManifestError):
            upgrade_core.parse_manifest(dict(self.BASE, box=box))


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_truncated_package_is_refused_by_size(self):
        path = self.root / "p.tar.gz"
        path.write_bytes(b"x" * 10)
        self.assertIn("大小不对", box_update.verify(path, "", 99))

    def test_a_wrong_hash_is_refused(self):
        path = self.root / "p.tar.gz"
        path.write_bytes(b"x" * 10)
        self.assertIn("SHA-256", box_update.verify(path, "0" * 64, 10))

    def test_the_right_package_passes(self):
        path = self.root / "p.tar.gz"
        path.write_bytes(b"x" * 10)
        self.assertEqual(box_update.verify(path, box_update.sha256_of(path), 10), "")

    def test_an_escaping_path_is_refused(self):
        evil = self.root / "evil.tar.gz"
        data = b"pwned"
        with tarfile.open(evil, "w:gz") as archive:
            info = tarfile.TarInfo("../../etc/shadow")
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
        with self.assertRaises(ValueError):
            box_update.extract(evil, self.root / "out")
        self.assertFalse((self.root / "etc" / "shadow").exists())

    def test_a_normal_package_unpacks(self):
        src = _tree(self.root / "src", {"server.py": "print(1)\n"})
        package = _targz(src, self.root / "ok.tar.gz")
        count = box_update.extract(package, self.root / "out")
        self.assertEqual(count, 1)
        self.assertTrue((self.root / "out" / "server.py").is_file())


class StageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = _tree(self.root / "home", {"server.py": "old\n", "venv/bin/python": "x",
                                               "env/mrrc.env": "SECRET=1\n"})
        self.src = _tree(self.root / "src", {"server.py": "new\n", "net_bt.py": "added\n",
                                             "venv/bin/python": "x", "env/mrrc.env": "x\n"})

    def tearDown(self):
        self.tmp.cleanup()

    def test_code_is_replaced_but_state_is_not(self):
        copied = box_update.stage_over(self.src, self.home)
        self.assertGreaterEqual(copied, 2)
        self.assertEqual((self.home / "server.py").read_text(), "new\n")
        self.assertTrue((self.home / "net_bt.py").is_file())
        self.assertEqual((self.home / "env" / "mrrc.env").read_text(), "SECRET=1\n",
                         "升级不能覆盖本机的 env（口令与 Cloud Hub 凭据都在里面）")
        self.assertEqual((self.home / "venv" / "bin" / "python").read_text(), "x")

    def test_runtime_dumps_are_not_copied_or_backed_up(self):
        """`ft8-slots` 是现场诊断留下的槽音频，实测能到 750 MB —— 不能进备份。"""
        (self.home / "ft8-slots").mkdir()
        (self.home / "ft8-slots" / "slot_1.raw").write_bytes(b"x" * 32)
        box_update.stage_over(self.src, self.home)
        self.assertTrue((self.home / "ft8-slots" / "slot_1.raw").is_file())

    def test_read_only_target_is_replaced(self):
        """A 0444 vendor file must not make the update fail with EACCES."""
        if os.name == "nt":
            self.skipTest("POSIX permissions")
        target = self.home / "server.py"
        os.chmod(target, 0o444)
        box_update.stage_over(self.src, self.home)
        self.assertEqual(target.read_text(), "new\n")

    def test_a_new_model_profile_lands_where_the_switcher_looks(self):
        """A hot-fix patch may add a model profile: `mrrc-radio` reads
        ``<home>/profiles``, while the repository keeps them under
        ``packaging/common/profiles``.  `linux/mrrc_update.sh` has always done
        this remap; a patch that skipped it installed the file where nothing
        looks (the 2026-11-15 FlexRadio FP would have hit exactly that)."""
        src = _tree(self.root / "src3", {
            "packaging/common/profiles/flex.env": "MRRC_RADIO_MODEL=flex\n"})
        box_update.stage_over(src, self.home)
        self.assertEqual((self.home / "profiles" / "flex.env").read_text(),
                         "MRRC_RADIO_MODEL=flex\n")
        self.assertTrue(
            (self.home / "packaging" / "common" / "profiles" / "flex.env").is_file(),
            "the repo-relative copy is kept, so a later source update still matches")

    def test_nothing_is_deleted(self):
        (self.home / "legacy.py").write_text("keep me\n")
        box_update.stage_over(self.src, self.home)
        self.assertTrue((self.home / "legacy.py").is_file())


class FixPackTests(unittest.TestCase):
    """修复包编号（`boxLine.fixpack`）：它**不参与**版本比较，只负责被看见。

    2026-10-22 现场：一台已发货盒子的公网入口 502 四天，而修复（`server.py` + 设置页）
    只有盒子源码树这条通道能承载。给这次交付一个能被人引用的编号（FP1），但版本号仍必须按
    **三段**前进——因为现场那台盒子的解析器是 `^v?(\d+)\.(\d+)\.(\d+)`，`1.28.2.1`
    在它眼里等于 `1.28.2`，判定「已是最新」就等于没发。设计：
    `docs/superpowers/specs/2026-10-22-box-fixpack-design.md`。
    """

    BOX = {"version": "1.28.5", "url": "https://example.invalid/tree.tar.gz",
           "sha256": "b" * 64, "size": 1234}

    def _manifest(self, **box):
        return upgrade_core.parse_manifest({
            "latest": "1.28.2",
            "installer": {"version": "1.28.2", "url": "https://example.invalid/setup.exe",
                          "sha256": "a" * 64, "size": 4242},
            "boxLine": dict(self.BOX, **box),
        })

    def test_the_number_rides_along_in_the_manifest(self):
        self.assertEqual(self._manifest(fixpack="FP1")["box"]["fixpack"], "FP1")

    def test_a_manifest_without_one_reads_as_empty(self):
        self.assertEqual(self._manifest()["box"]["fixpack"], "")

    def test_a_malformed_number_is_refused(self):
        """宁可拒读清单，也不在页面上显示一个错编号。"""
        for bad in ("fix1", "FP", "FPx", "1"):
            with self.assertRaises(upgrade_core.ManifestError, msg=bad):
                self._manifest(fixpack=bad)

    def test_the_comparison_ignores_it(self):
        """整个设计的地基：FP 只被显示，绝不进入「谁比谁新」。"""
        plain = upgrade_core.check_box("1.28.0", self._manifest())
        tagged = upgrade_core.check_box("1.28.0", self._manifest(fixpack="FP7"))
        self.assertEqual(plain["available"], tagged["available"])
        self.assertEqual(plain["latest"], tagged["latest"])
        self.assertEqual(tagged["latest_fixpack"], "FP7")
        self.assertEqual(plain["latest_fixpack"], "")

    def test_write_fixpack_stamps_and_clears(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = _tree(Path(tmp) / "home", {})
            box_update.write_fixpack(home, "FP2")
            self.assertEqual((home / "fixpack.txt").read_text(encoding="utf-8").strip(), "FP2")
            box_update.write_fixpack(home, "")
            self.assertFalse((home / "fixpack.txt").exists(),
                             "换了一个没有 FP 的包，页面还在报上一代的编号")

    def test_read_fixpack_is_empty_without_a_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(box_update.read_fixpack(Path(tmp)), "")


class VersionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_version_txt_wins(self):
        tree = _tree(self.root / "t", {"version.txt": "9.9.9\n", "CHANGELOG.md": "## [v1.0.0]\n"})
        self.assertEqual(box_update.version_in(tree), "9.9.9")

    def test_the_changelog_is_the_fallback(self):
        tree = _tree(self.root / "t", {"CHANGELOG.md": "# x\n\n## [v1.2.3] — today\n"})
        self.assertEqual(box_update.version_in(tree), "1.2.3")

    def test_write_version_stamps_both_files(self):
        home = _tree(self.root / "home", {})
        box_update.write_version(home, "1.2.3")
        self.assertEqual((home / "version.txt").read_text().strip(), "1.2.3")
        self.assertEqual((home / "VERSION").read_text().strip(), "1.2.3")



class DiscoverabilityTests(unittest.TestCase):
    """用户找不到入口就等于没做。卡在 `/settings`，菜单里得有一步直达。"""

    ROOT = Path(__file__).resolve().parents[1]

    def test_the_menu_links_straight_to_the_card(self):
        import re
        index = (self.ROOT / "static" / "index.html").read_text(encoding="utf-8")
        match = re.search(r'<li>\s*<a[^>]*href="settings\.html#card-update"[^>]*>',
                          index, re.S)
        self.assertIsNotNone(match, "☰ 菜单里没有「软件更新」这一步")
        block = match.group(0) if match else ""      # 上一行已经断言过；这里只是给类型检查器一个形状
        self.assertIn('target="_blank"', block)
        self.assertNotIn("data-action", block, "它必须是普通链接，不是 JS 菜单项")

    def test_the_update_block_does_not_use_undefined_helpers(self):
        """`$` 是 support.html 的助手，settings.html 里**没有** —— 用了就是白屏。

        2026-10-18 现场：卡片一直「读取中…」，检查按钮毫无反应，因为那一块
        第一行 `$("up-info")` 就抛 ReferenceError，整段逻辑根本没跑。
        """
        page = (self.ROOT / "static" / "settings.html").read_text(encoding="utf-8")
        start = page.index("// ── 软件更新")
        block = page[start:page.index("})();", start)]
        self.assertNotIn("$(", block, "settings.html 里没有 $ 助手")
        self.assertIn("document.getElementById", block)

    def test_the_menu_footer_shows_the_fix_pack_number(self):
        """页脚是用户天天看到的那一行；只在更新卡里显示，FP 号就没人会引用它。"""
        root = Path(__file__).resolve().parents[1]
        js = (root / "static" / "ft710_main.js").read_text(encoding="utf-8")
        self.assertIn("msg.fixpack", js)
        source = (root / "server.py").read_text(encoding="utf-8")
        self.assertIn('"fixpack": box_update.read_fixpack(', source)

    def test_the_update_card_shows_the_fix_pack_number(self):
        """用户能引用的只有界面上那串东西；卡片不显示，FP 号就只活在清单里。"""
        text = (Path(__file__).resolve().parents[1] / "static" / "settings.html").read_text(
            encoding="utf-8")
        self.assertIn("current_fixpack", text)
        self.assertIn("latest_fixpack", text)
    def test_the_settings_page_has_the_card(self):
        page = (self.ROOT / "static" / "settings.html").read_text(encoding="utf-8")
        for hook in ('id="card-update"', 'id="up-check"', 'id="up-apply"',
                     'id="up-pill"', 'id="up-info"'):
            self.assertIn(hook, page)
        self.assertIn("/api/update/apply", page)
        self.assertIn("/api/update/state", page)


class PatchStampTests(unittest.TestCase):
    """热修包必须把自己的版本号盖上去（2026-10-27，现场 217 盒子）。

    根因不是补丁包坏了，是**契约漏了一个键**：`apply()` 读 `plan["version"]`，
    而 `check_box()` 的两个分支都只返回 `latest`。整包自带 `version.txt`，所以
    `version_in(tree)` 一直默默替它兜住，这条路径从没被走到；热修包只有几个文件、
    没有 `version.txt`，于是：

        write_version(home, "" or "")  →  `if not version: return`  →  静默 no-op

    结果就是 217 盒子上的样子：下载成功、覆盖成功、服务重启成功（
    `ActiveEnterTimestamp` 07:11:08）、页面回来说"已重启"——**版本号仍是旧的**，
    更新卡于是永远提示同一个热修。修复包（`packaging/patch`）里没有 `version.txt`
    时，这个洞就露出来了。
    """

    BOX = {
        "version": "1.28.12", "url": "https://x/full.tar.gz",
        "sha256": "b" * 64, "size": 18676537, "fixpack": "FP8",
        "patch": {
            "version": "1.28.12", "requires": "1.28.11",
            "url": "https://x/patch.tar.gz", "sha256": "c" * 64, "size": 3003,
        },
    }
    BASE = {"latest": "1.28.6", "installer": {
        "version": "1.28.6", "url": "https://x/app.exe", "sha256": "a" * 64,
        "size": 100}, "minSupported": "", "mandatory": False}

    def test_a_patch_plan_names_the_version_it_installs(self):
        manifest = upgrade_core.parse_manifest(dict(self.BASE, box=dict(self.BOX)))
        plan = upgrade_core.check_box("1.28.11", manifest)
        self.assertTrue(plan.get("patch"))
        self.assertEqual(plan["version"], "1.28.12",
                         "计划里必须有要装的那个版本 —— apply() 读的就是这个键")
        self.assertEqual(plan["fixpack"], "FP8")

    def test_a_full_plan_names_the_version_it_installs(self):
        manifest = upgrade_core.parse_manifest(dict(self.BASE, box=dict(self.BOX)))
        plan = upgrade_core.check_box("1.28.1", manifest)
        self.assertFalse(plan.get("patch"))
        self.assertEqual(plan["version"], "1.28.12")
        self.assertEqual(plan["fixpack"], "FP8")

    def test_a_patch_without_a_version_file_still_stamps_the_tree(self):
        """热修包的形状：几个文件，**没有** version.txt / fixpack.txt。"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        home = _tree(root / "home", {"server.py": "old\n", "version.txt": "1.28.11\n"})
        src = _tree(root / "src", {"linux/fix_resolv_conf.sh": "# new\n"})
        package = _targz(src, root / "patch.tar.gz")
        manifest = upgrade_core.parse_manifest(dict(self.BASE, box=dict(self.BOX)))
        plan = dict(upgrade_core.check_box("1.28.11", manifest),
                    url="https://x/patch.tar.gz",
                    sha256=box_update.sha256_of(package),
                    size=package.stat().st_size)

        def opener(*_a, **_k):
            response = mock.MagicMock()
            response.__enter__.return_value = io.BytesIO(package.read_bytes())
            response.__exit__.return_value = False
            return response

        box_update.reset()
        self.addCleanup(box_update.reset)
        with mock.patch.dict(os.environ, {"MRRC_UPDATE_DIR": str(root / "state")}):
            state = box_update.apply(plan, home, opener=opener,
                                     spawn=lambda *a: None, runner=lambda: None)
        self.assertEqual(state["state"], box_update.STATE_DONE, state)
        self.assertEqual((home / "version.txt").read_text().strip(), "1.28.12",
                         "热修之后版本号必须跟着走，否则更新卡永远提示同一个热修")
        self.assertEqual((home / "fixpack.txt").read_text().strip(), "FP8")

    def test_an_unstampable_version_fails_loudly_instead_of_claiming_success(self):
        """版本号写不进去时说"已重启"就是撒谎 —— 页面会永远提示同一个更新。"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        home = _tree(root / "home", {"server.py": "old\n", "version.txt": "1.28.11\n"})
        # 包里不带 version.txt：否则读回来的就是包里的值，测不到"写不进去"。
        src = _tree(root / "src", {"server.py": "new\n"})
        package = _targz(src, root / "full.tar.gz")
        manifest = upgrade_core.parse_manifest(dict(self.BASE, box=dict(self.BOX)))
        plan = dict(upgrade_core.check_box("1.28.1", manifest),
                    url="https://x/full.tar.gz",
                    sha256=box_update.sha256_of(package),
                    size=package.stat().st_size)

        def opener(*_a, **_k):
            response = mock.MagicMock()
            response.__enter__.return_value = io.BytesIO(package.read_bytes())
            response.__exit__.return_value = False
            return response

        box_update.reset()
        self.addCleanup(box_update.reset)
        # 只读的 version.txt：写入会抛异常，这正是要暴露的那一类失败。
        (home / "version.txt").chmod(0o444)
        self.addCleanup(lambda: (home / "version.txt").chmod(0o644))
        with mock.patch.dict(os.environ, {"MRRC_UPDATE_DIR": str(root / "state")}):
            state = box_update.apply(plan, home, opener=opener,
                                     spawn=lambda *a: None, runner=lambda: None)
        self.assertEqual(state["state"], box_update.STATE_FAILED, state)
        self.assertIn("version", (state.get("detail") or "").lower())


class ApplyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = _tree(self.root / "home", {"server.py": "old\n", "version.txt": "1.0.0\n"})
        self.src = _tree(self.root / "src", {"server.py": "new\n", "version.txt": "1.1.0\n"})
        self.package = _targz(self.src, self.root / "pkg.tar.gz", prefix="tree")
        self.plan = {"version": "1.1.0", "url": "https://example/pkg.tar.gz",
                     "sha256": box_update.sha256_of(self.package),
                     "size": self.package.stat().st_size}
        box_update.reset()

    def tearDown(self):
        self.tmp.cleanup()
        box_update.reset()

    def _opener_for(self, package: Path):
        def opener(*_a, **_k):
            response = mock.MagicMock()
            response.__enter__.return_value = io.BytesIO(package.read_bytes())
            response.__exit__.return_value = False
            return response
        return opener

    def _opener(self, *_a, **_k):
        """setUp 那个包的 opener（既有用例都用它）。"""
        return self._opener_for(self.package)(*_a, **_k)

    def _package_with(self, name: str, files: dict) -> tuple:
        """另一个源码包 + 指向它的 plan（不动 setUp 那个）。"""
        src = _tree(self.root / name, files)
        package = _targz(src, self.root / f"{name}.tar.gz", prefix="tree")
        plan = dict(self.plan, url=f"https://example/{name}.tar.gz",
                    sha256=box_update.sha256_of(package),
                    size=package.stat().st_size)
        return package, plan

    def test_the_packages_fix_pack_is_stamped_onto_the_installed_tree(self):
        package, plan = self._package_with("src_fp", {
            "server.py": "new\n", "version.txt": "1.1.0\n", "fixpack.txt": "FP1\n"})
        with mock.patch.dict(os.environ, {"MRRC_UPDATE_DIR": str(self.root / "state_fp")}):
            box_update.apply(plan, self.home, opener=self._opener_for(package),
                             spawn=lambda *a: None, runner=lambda: None)
        self.assertEqual((self.home / "fixpack.txt").read_text(encoding="utf-8").strip(), "FP1")

    def test_a_package_without_one_clears_the_previous_number(self):
        """否则换了没有 FP 的包，页面还在报上一代——那比不显示更糟。"""
        home = _tree(self.root / "home_fp", {"server.py": "old\n", "version.txt": "1.0.0\n",
                                               "fixpack.txt": "FP1\n"})
        package, plan = self._package_with("src_plain", {
            "server.py": "new\n", "version.txt": "1.1.0\n"})
        with mock.patch.dict(os.environ, {"MRRC_UPDATE_DIR": str(self.root / "state_plain")}):
            box_update.apply(plan, home, opener=self._opener_for(package),
                             spawn=lambda *a: None, runner=lambda: None)
        self.assertFalse((home / "fixpack.txt").exists())

    def test_the_whole_flow_stages_versions_and_restarts(self):
        restarted = []
        spawned = []
        with mock.patch.dict(os.environ, {"MRRC_UPDATE_DIR": str(self.root / "state")}):
            state = box_update.apply(self.plan, self.home, opener=self._opener,
                                     spawn=lambda home, rollback: spawned.append(rollback),
                                     runner=lambda: restarted.append(True))
            self.assertEqual((self.home / "server.py").read_text(), "new\n")
            self.assertEqual((self.home / "version.txt").read_text().strip(), "1.1.0")
            rollback = spawned[0]
            self.assertTrue(Path(rollback).is_file(), "回滚包必须先存在")
            self.assertEqual(restarted, [True])
            self.assertEqual(state["state"], box_update.STATE_DONE)
            # 回滚包里是**旧**代码
            with tarfile.open(rollback, "r:gz") as archive:
                member = archive.extractfile("server.py")
                self.assertIsNotNone(member, "回滚包里必须有 server.py")
                self.assertEqual(member.read().decode() if member else "", "old\n")

    def test_a_bad_hash_fails_before_touching_anything(self):
        plan = dict(self.plan, sha256="0" * 64)
        with mock.patch.dict(os.environ, {"MRRC_UPDATE_DIR": str(self.root / "state")}):
            state = box_update.apply(plan, self.home, opener=self._opener,
                                     spawn=lambda *a: self.fail("不该重启"),
                                     runner=lambda: self.fail("不该重启"))
            self.assertEqual(state["state"], box_update.STATE_FAILED)
            self.assertEqual((self.home / "server.py").read_text(), "old\n")

    def test_the_watchdog_restores_and_restarts_without_root(self):
        command = box_update.watchdog_command(Path("/opt/mrrc_modern"),
                                              Path("/tmp/rollback.tar.gz"),
                                              after=1, poll=1)
        self.assertIn("tar -xzf /tmp/rollback.tar.gz -C /opt/mrrc_modern", command)
        self.assertIn("api/health", command)
        self.assertIn("pkill -f 'venv/bin/python server.py'", command,
                      "回滚后的重启不能依赖 root helper")

    def test_the_watchdog_accepts_a_server_that_answers_401(self):
        """探活判据 = 「有没有 HTTP 应答」，不是 2xx（2026-10-25）。

        `/api/health` 不是公开路径：盒子从回环问也要令牌，所以它答 401。
        曾经用 `curl -skf`，而 `-f` 把 401 也算失败 —— 后果是新树已经起来在服务，
        看门狗 90 秒后照样把备份翻回来，**每次升级静默回滚**（实测 `-f` 退出码 22）。
        同一个判据在 `launcher_net.answers()` 里已经写对过一次：任何状态码都算在服务。
        """
        command = box_update.watchdog_command(Path("/opt/mrrc_modern"),
                                              Path("/tmp/rollback.tar.gz"),
                                              after=1, poll=1)
        self.assertNotIn("-skf", command, "-f 会把 401 当失败 —— 升级后每次都回滚")
        self.assertIn("%{http_code}", command, "判据必须是 HTTP 状态码")
        self.assertIn('!= "000"', command, "只有连不上（000）才算没起来")


class DownloadResumeTests(unittest.TestCase):
    """断流不是成功；续传从断点开始（2026-12-01 现场：盒子上躺着 0 B 与 1 MiB 的包）。"""

    def _fake(self, bodies, statuses=None):
        """一个 opener：每次调用取下一段 body（模拟"这次收到这么多就断了"）。"""
        import io

        bodies = list(bodies)
        statuses = list(statuses or [206] * len(bodies))

        class Resp(io.BytesIO):
            def __init__(self, body, status):
                super().__init__(body)
                self.status = status

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        calls = []

        def opener(request, timeout=0):
            calls.append(dict(request.header_items()))
            return Resp(bodies.pop(0), statuses.pop(0))

        return opener, calls

    def test_a_short_body_is_not_success(self):
        import box_update
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "p.tar.gz"
            opener, _calls = self._fake([b"x" * 10])
            with self.assertRaises(OSError):
                box_update.download("http://x/p", dest, opener=opener,
                                    expected_size=100, attempts=1, sleep=lambda _s: None)

    def test_it_resumes_from_where_it_stopped(self):
        import box_update
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "p.tar.gz"
            # 第一轮 10 字节就断（206），第二轮把剩下的 90 字节补齐（206）
            opener, calls = self._fake([b"a" * 10, b"b" * 90])
            wrote = box_update.download("http://x/p", dest, opener=opener,
                                        expected_size=100, attempts=3, sleep=lambda _s: None)
            self.assertEqual(wrote, 100)
            self.assertEqual(dest.stat().st_size, 100)
            self.assertEqual(dest.read_bytes(), b"a" * 10 + b"b" * 90)
            # 第二轮带了 Range，从 10 开始
            self.assertEqual(calls[1].get("Range"), "bytes=10-")

    def test_a_server_that_ignores_range_starts_over(self):
        import box_update
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "p.tar.gz"
            dest.write_bytes(b"z" * 10)          # 上一轮的残片
            # 服务端回 200（不认 Range）并给整份 100 字节
            opener, _calls = self._fake([b"c" * 100], statuses=[200])
            wrote = box_update.download("http://x/p", dest, opener=opener,
                                        expected_size=100, attempts=2, sleep=lambda _s: None)
            self.assertEqual(wrote, 100)
            self.assertEqual(dest.read_bytes(), b"c" * 100, "不能把整份追加到旧尾巴上")


if __name__ == "__main__":
    unittest.main()

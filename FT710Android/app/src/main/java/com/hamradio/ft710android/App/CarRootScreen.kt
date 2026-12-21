package com.hamradio.ft710android.App

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.hamradio.ft710android.Data.CarMetrics
import com.hamradio.ft710android.Data.SettingsStore
import com.hamradio.ft710android.Network.AuthResult
import com.hamradio.ft710android.UI.CarMainScreen
import com.hamradio.ft710android.UI.CarMenu
import com.hamradio.ft710android.UI.MrrcColors
import com.hamradio.ft710android.UI.MrrcSurfaces
import com.hamradio.ft710android.UI.SettingsScreen
import com.hamradio.ft710android.UI.UiPrefs
import com.hamradio.ft710android.UI.UiPrefsFlow
import com.hamradio.ft710android.ViewModel.MainViewModel
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

/**
 * 车机版根界面（BuildConfig.CAR_EDITION）：
 *
 * - 启动自动登录：保存过 host/port/加密密码 → 直接 `vm.connect`，不显示登录表单；
 * - 网络类失败按 [CarRetryPolicy] 退避自动重连（1→2→4→8→15→30s），401/429 停止自动重试；
 * - 主屏里掉线（任一必需通道断开）自动重连；每次重试前强制松开 PTT；
 * - 回前台/亮屏（ON_START）立刻重置退避并立即尝试；
 * - 手动「断开连接」/ 退出登录后停止自动重连，等用户按「连接」。
 *
 * 复用现有 MainViewModel / ConnectionManager / PTTManager / 权限与 AppSetup 流程；
 * 手机版 `RootScreen` 一行未改。
 */
/** 车机版「完整设置」相对手机版的密度放大倍数（1280×720 上 13sp → 约 23px）。 */
private const val CAR_SETTINGS_DENSITY_SCALE = 1.75f

@Composable
fun CarRootScreen(
    vm: MainViewModel,
    settings: SettingsStore,
) {
    val prefs by UiPrefsFlow(settings).collectAsState(initial = UiPrefs())
    // 频谱带宽档位：与手机版同一条路（偏好变了就推给连接层）
    LaunchedEffect(prefs.spectrumProfile) { vm.setSpectrumProfile(prefs.spectrumProfile) }

    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    val lifecycleOwner = LocalLifecycleOwner.current

    var loggedIn by rememberSaveable { mutableStateOf(false) }
    var showMenu by rememberSaveable { mutableStateOf(false) }
    var showFullSettings by rememberSaveable { mutableStateOf(false) }
    var editing by rememberSaveable { mutableStateOf(false) }
    var autoMode by rememberSaveable { mutableStateOf(true) }
    var credsLoaded by remember { mutableStateOf(false) }
    var savedHost by rememberSaveable { mutableStateOf("") }
    var savedPort by rememberSaveable { mutableStateOf("") }
    // 密码不进 rememberSaveable（SavedState bundle 是明文）；重建时从 SettingsStore 重新读
    var savedPw by remember { mutableStateOf<String?>(null) }
    var authEpoch by remember { mutableIntStateOf(0) }
    var retryTick by remember { mutableIntStateOf(0) }
    var resumeTick by remember { mutableIntStateOf(0) }
    var link by remember { mutableStateOf(CarLinkUi()) }
    var formBusy by remember { mutableStateOf(false) }
    var formError by remember { mutableStateOf<String?>(null) }

    // 启动读取已保存凭据（加密密码走 Keystore）
    LaunchedEffect(Unit) {
        savedHost = settings.host.first()
        savedPort = settings.port.first()
        savedPw = settings.savedPassword()
        credsLoaded = true
    }

    // 回前台/息屏唤醒（ON_START）→ 重置退避、立即重连
    DisposableEffect(lifecycleOwner) {
        val obs =
            LifecycleEventObserver { _, event ->
                if (event == Lifecycle.Event.ON_START) resumeTick++
            }
        lifecycleOwner.lifecycle.addObserver(obs)
        onDispose { lifecycleOwner.lifecycle.removeObserver(obs) }
    }

    // 登录成功后权限申请（无麦克风权限 = 键控但无调制，必须让用户看见）
    val notifLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { }
    val micLauncher =
        rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (!granted) {
                vm.showNotice("未授予麦克风权限：发射没有话音（系统设置 → 应用 → MRRC 车机版 → 权限 → 麦克风）")
            } else {
                vm.onMicPermissionChanged()
            }
        }
    LaunchedEffect(loggedIn) {
        if (!loggedIn) return@LaunchedEffect
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            micLauncher.launch(Manifest.permission.RECORD_AUDIO)
        }
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            notifLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
    }

    // 自动登录 / 自动重连主循环：所有状态变化（编辑服务器、手动断开、重试、回前台）通过 key 重启动
    LaunchedEffect(credsLoaded, autoMode, editing, savedHost, savedPort, savedPw, authEpoch, resumeTick, retryTick) {
        if (!credsLoaded || !autoMode || editing) return@LaunchedEffect
        val pw = savedPw
        if (pw.isNullOrEmpty()) return@LaunchedEffect
        val policy = CarRetryPolicy()
        while (isActive) {
            if (vm.connected.value) {
                link = CarLinkUi(kind = CarLinkKind.Connected)
                policy.reset()
                // 已连接：挂起直到掉线；ON_START 等 key 变化会取消本协程并重启
                vm.connected.first { !it }
                vm.onPttRelease()
                link = CarLinkUi(kind = CarLinkKind.Retrying, attempt = 0, waitMs = 1_000L, detail = "连接断开")
                delay(1_000L)
                continue
            }
            link = CarLinkUi(kind = CarLinkKind.Connecting, attempt = policy.attempts)
            vm.onPttRelease()
            val res =
                try {
                    vm.connect(savedHost, savedPort, pw)
                } catch (ce: CancellationException) {
                    throw ce
                } catch (t: Throwable) {
                    AuthResult.Failure(0, t.message ?: "连接失败")
                }
            when (res) {
                is AuthResult.Success -> {
                    val ok = withTimeoutOrNull(5_000L) { vm.connected.first { it } } != null
                    if (ok) {
                        loggedIn = true
                        link = CarLinkUi(kind = CarLinkKind.Connected)
                        policy.reset()
                    } else {
                        val wait = policy.nextDelayMs()
                        link =
                            CarLinkUi(
                                kind = CarLinkKind.Retrying,
                                attempt = policy.attempts,
                                waitMs = wait,
                                detail = "已登录，但通道未连上",
                            )
                        delay(wait)
                    }
                }

                is AuthResult.Failure -> {
                    if (!CarRetryPolicy.shouldAutoRetry(res.status)) {
                        loggedIn = false
                        autoMode = false
                        link =
                            CarLinkUi(
                                kind = CarLinkKind.Failed,
                                attempt = policy.attempts,
                                status = res.status,
                                detail = res.message.ifEmpty { "登录失败" },
                            )
                        break
                    }
                    val wait = policy.nextDelayMs()
                    link =
                        CarLinkUi(
                            kind = CarLinkKind.Retrying,
                            attempt = policy.attempts,
                            waitMs = wait,
                            detail = res.message.take(80),
                        )
                    delay(wait)
                }
            }
        }
    }

    // 大字号连接/登录表单提交（预填保存值；成功即保存并进入主屏）
    val manualConnect: (String, String, String) -> Unit = { h, p, pw ->
        if (!formBusy) {
            val host = h.trim()
            val port = p.trim()
            formBusy = true
            formError = null
            scope.launch {
                val res =
                    try {
                        vm.connect(host, port, pw)
                    } catch (ce: CancellationException) {
                        throw ce
                    } catch (t: Throwable) {
                        AuthResult.Failure(0, t.message ?: "连接失败")
                    }
                when (res) {
                    is AuthResult.Success -> {
                        settings.save(host, port, pw)
                        savedHost = host
                        savedPort = port
                        savedPw = pw
                        editing = false
                        autoMode = true
                        loggedIn = true
                        link = CarLinkUi(kind = CarLinkKind.Connected)
                        authEpoch++
                    }

                    is AuthResult.Failure -> {
                        formError =
                            when (res.status) {
                                401 -> "密码错误"
                                429 -> "尝试过于频繁，请稍后再试"
                                else -> "连接失败：${res.message.take(80)}"
                            }
                    }
                }
                formBusy = false
            }
        }
    }

    val doDisconnect: () -> Unit = {
        vm.disconnect()
        showMenu = false
        showFullSettings = false
        loggedIn = false
        autoMode = false
        editing = false
        link = CarLinkUi(kind = CarLinkKind.Idle)
        authEpoch++
    }

    AppSetup(keepScreenOn = prefs.keepScreenOn, onTxRelease = { vm.onPttRelease() })

    BackHandler(enabled = loggedIn && (showFullSettings || showMenu)) {
        if (showFullSettings) {
            showFullSettings = false
            showMenu = true
        } else {
            showMenu = false
        }
    }

    Box(
        Modifier
            .fillMaxSize()
            .background(MrrcColors.BgPrimary)
            .windowInsetsPadding(WindowInsets.safeDrawing),
    ) {
        BoxWithConstraints(Modifier.fillMaxSize()) {
            val m = remember(maxWidth, maxHeight) { CarMetrics(maxWidth.value.toInt(), maxHeight.value.toInt()) }
            when {
                !loggedIn -> {
                    CarConnectScreen(
                        m = m,
                        savedHost = savedHost,
                        savedPort = savedPort,
                        savedPw = savedPw,
                        editing = editing,
                        autoMode = autoMode,
                        link = link,
                        formBusy = formBusy,
                        formError = formError,
                        onManualConnect = manualConnect,
                        onPrimary = {
                            autoMode = true
                            retryTick++
                        },
                        onEdit = {
                            editing = true
                            formError = null
                        },
                        onCancelEdit = {
                            editing = false
                            formError = null
                        },
                    )
                }

                showFullSettings -> {
                    // 手机版 SettingsScreen 的字号按手机 dp（10~13sp）写死，在车机屏上太小：
                    // 整页用 1.75× 密度放大（dp/sp 一起放大，内容可滚动），不复制一份设置逻辑。
                    val density = LocalDensity.current
                    CompositionLocalProvider(
                        LocalDensity provides Density(
                            density = density.density * CAR_SETTINGS_DENSITY_SCALE,
                            fontScale = density.fontScale,
                        ),
                    ) {
                        SettingsScreen(
                            vm = vm,
                            settings = settings,
                            prefs = prefs,
                            onBack = {
                                showFullSettings = false
                                showMenu = true
                            },
                            onLoggedOut = {
                                loggedIn = false
                                showFullSettings = false
                                showMenu = false
                                savedPw = null
                                autoMode = false
                                editing = false
                                link = CarLinkUi(kind = CarLinkKind.Idle)
                                authEpoch++
                            },
                        )
                    }
                }

                showMenu -> {
                    CarMenu(
                        vm = vm,
                        settings = settings,
                        prefs = prefs,
                        m = m,
                        onBack = { showMenu = false },
                        onOpenSettings = {
                            showMenu = false
                            showFullSettings = true
                        },
                        onDisconnect = doDisconnect,
                    )
                }

                else -> {
                    CarMainScreen(
                        vm = vm,
                        prefs = prefs,
                        m = m,
                        link = link,
                        onOpenMenu = { showMenu = true },
                        onAfVol = { v -> scope.launch { settings.putAfVol(v) } },
                        onReconnect = {
                            autoMode = true
                            retryTick++
                        },
                    )
                }
            }
        }
    }
}

/** 大字号车机连接页（自动连接状态 / 登录表单）。 */
@Composable
private fun CarConnectScreen(
    m: CarMetrics,
    savedHost: String,
    savedPort: String,
    savedPw: String?,
    editing: Boolean,
    autoMode: Boolean,
    link: CarLinkUi,
    formBusy: Boolean,
    formError: String?,
    onManualConnect: (String, String, String) -> Unit,
    onPrimary: () -> Unit,
    onEdit: () -> Unit,
    onCancelEdit: () -> Unit,
) {
    val showForm = editing || savedPw.isNullOrEmpty()
    val pad = m.pagePad.dp
    val gap = m.gap.dp
    val btnH = m.dialogButtonHeight.dp
    Column(
        Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = pad * 2, vertical = pad),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center,
    ) {
        Text(
            "MRRC 车机版",
            color = MrrcColors.Accent,
            fontSize = (m.dialogTitleFontSize * 1.35f).sp,
            fontWeight = FontWeight.Bold,
        )
        Text(
            "自动登录 · 驾驶仪表盘",
            color = MrrcColors.TextSecondary,
            fontSize = m.smallFontSize.sp,
        )
        Spacer(Modifier.height(pad * 2))

        if (showForm) {
            var host by remember(savedHost) { mutableStateOf(savedHost) }
            var port by remember(savedPort) { mutableStateOf(savedPort) }
            var password by remember(savedPw) { mutableStateOf(savedPw ?: "") }
            val fieldStyle = TextStyle(fontSize = m.listFontSize.sp, color = MrrcColors.TextPrimary)
            val fieldColors =
                OutlinedTextFieldDefaults.colors(
                    focusedTextColor = MrrcColors.TextPrimary,
                    unfocusedTextColor = MrrcColors.TextPrimary,
                    focusedBorderColor = MrrcColors.Accent,
                    unfocusedBorderColor = MrrcColors.Border,
                    focusedLabelColor = MrrcColors.Accent,
                    unfocusedLabelColor = MrrcColors.TextSecondary,
                    cursorColor = MrrcColors.Accent,
                )
            OutlinedTextField(
                host,
                { host = it },
                label = { Text("服务器") },
                singleLine = true,
                textStyle = fieldStyle,
                colors = fieldColors,
                modifier = Modifier.fillMaxWidth(),
            )
            Spacer(Modifier.height(gap))
            OutlinedTextField(
                port,
                { port = it },
                label = { Text("端口") },
                singleLine = true,
                textStyle = fieldStyle,
                colors = fieldColors,
                modifier = Modifier.fillMaxWidth(),
            )
            Spacer(Modifier.height(gap))
            OutlinedTextField(
                password,
                { password = it },
                label = { Text("密码") },
                singleLine = true,
                visualTransformation = PasswordVisualTransformation(),
                textStyle = fieldStyle,
                colors = fieldColors,
                modifier = Modifier.fillMaxWidth(),
            )
            formError?.let {
                Spacer(Modifier.height(gap))
                Text(it, color = MrrcColors.Danger, fontSize = m.listFontSize.sp)
            }
            Spacer(Modifier.height(pad))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(gap)) {
                Button(
                    onClick = { onManualConnect(host, port, password) },
                    enabled = !formBusy,
                    colors = ButtonDefaults.buttonColors(containerColor = MrrcColors.Accent, contentColor = MrrcColors.BgPrimary),
                    modifier = Modifier.weight(1f).height(btnH),
                ) {
                    Text(
                        if (formBusy) "连接中…" else "连接",
                        fontSize = m.dialogButtonFontSize.sp,
                        fontWeight = FontWeight.Bold,
                    )
                }
                if (editing && !savedPw.isNullOrEmpty()) {
                    OutlinedButton(
                        onClick = onCancelEdit,
                        enabled = !formBusy,
                        modifier = Modifier.height(btnH),
                    ) {
                        Text("取消", color = MrrcColors.TextPrimary, fontSize = m.dialogButtonFontSize.sp)
                    }
                }
            }
            Spacer(Modifier.height(gap))
            Text(
                "局域网：主机 192.168.x.x / 端口 8888\n云端：主机 <呼号>.mrrc.vlsc.net / 端口 443",
                color = MrrcColors.TextSecondary,
                fontSize = m.smallFontSize.sp,
            )
        } else {
            Column(
                Modifier
                    .fillMaxWidth()
                    .background(MrrcSurfaces.Panel, RoundedCornerShape(gap))
                    .border(1.dp, MrrcSurfaces.Stroke, RoundedCornerShape(gap))
                    .padding(pad),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Text("$savedHost:$savedPort", color = MrrcColors.TextSecondary, fontSize = m.listFontSize.sp)
                Spacer(Modifier.height(gap))
                val (statusText, statusColor) =
                    when (link.kind) {
                        CarLinkKind.Connecting -> {
                            "正在连接…" to MrrcColors.Accent
                        }

                        CarLinkKind.Retrying -> {
                            val secs = ((link.waitMs + 999) / 1000).coerceAtLeast(1)
                            "连接失败，$secs 秒后自动重试（第 ${link.attempt} 次）\n${link.detail}" to MrrcColors.Warning
                        }

                        CarLinkKind.Connected -> {
                            "已连接" to MrrcColors.Success
                        }

                        CarLinkKind.Failed -> {
                            "连接失败：${link.detail}" to MrrcColors.Danger
                        }

                        CarLinkKind.Idle -> {
                            if (autoMode) "准备连接…" to MrrcColors.TextSecondary else "已断开" to MrrcColors.TextSecondary
                        }
                    }
                Text(
                    statusText,
                    color = statusColor,
                    fontSize = m.listFontSize.sp,
                    fontWeight = FontWeight.Bold,
                    lineHeight = (m.listFontSize * 1.35f).sp,
                )
            }
            Spacer(Modifier.height(pad))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(gap)) {
                Button(
                    onClick = onPrimary,
                    colors = ButtonDefaults.buttonColors(containerColor = MrrcColors.Accent, contentColor = MrrcColors.BgPrimary),
                    modifier = Modifier.weight(1f).height(btnH),
                ) {
                    Text(
                        if (autoMode && link.kind != CarLinkKind.Idle) "立即重试" else "连接",
                        fontSize = m.dialogButtonFontSize.sp,
                        fontWeight = FontWeight.Bold,
                    )
                }
                OutlinedButton(
                    onClick = onEdit,
                    modifier = Modifier.height(btnH),
                ) {
                    Text("修改服务器", color = MrrcColors.TextPrimary, fontSize = m.dialogButtonFontSize.sp)
                }
            }
        }
    }
}

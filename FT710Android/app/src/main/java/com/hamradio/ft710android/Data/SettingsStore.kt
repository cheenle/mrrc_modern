package com.hamradio.ft710android.Data

import android.content.Context
import androidx.datastore.preferences.core.MutablePreferences
import androidx.datastore.preferences.core.booleanPreferencesKey
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.intPreferencesKey
import androidx.datastore.preferences.core.longPreferencesKey
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import com.hamradio.ft710android.PTT.CarKeyBinding
import com.hamradio.ft710android.PTT.CarKeyMap
import com.hamradio.ft710android.PTT.HardwarePttConfig
import com.hamradio.ft710android.PTT.HardwarePttMode
import com.hamradio.ft710android.Spectrum.SpectrumTiers
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.withContext

private val Context.dataStore by preferencesDataStore(name = "settings")

/**
 * host/port 与全部本地偏好存 DataStore；password/token 用 Keystore 加密（AndroidKeyStore AES-GCM），密文存 SharedPreferences。
 * 偏好语义逐条对齐手机端 Web 的 cookie 键（ft710_afVol / ft710_micVol / scopeTheme / scopeFloor / scopeCeil / …）。
 */

/**
 * 登录页真正需要的那四样。**抽出来的唯一目的是可测性**：`SettingsStore` 一构造就会
 * `KeyStore.getInstance("AndroidKeyStore")`，而 Robolectric 没有这个 provider
 * （实测 `KeyStoreException: AndroidKeyStore not found`）→ 登录页在 JVM 上根本渲染不出来，
 * 也就没法量"文字看不看得见"。登录页依赖这个窄接口后，测试可以传一个假实现。
 *
 * 不改生产的错误语义（不做 runCatching 吞异常），只是把依赖面收窄。
 */
interface LoginCredentials {
    val host: Flow<String>
    val port: Flow<String>

    suspend fun savedPassword(): String?

    suspend fun save(
        host: String,
        port: String,
        password: String,
    )
}

/**
 * 车机版菜单/按键映射页需要的偏好写入面（抽窄接口为了 Robolectric 可测：
 * 完整 SettingsStore 一构造就会碰 AndroidKeyStore，而 Robolectric 没有它）。
 */
interface CarSettingsWriter {
    suspend fun putCarKeys(list: List<CarKeyBinding>)

    suspend fun putCarStepHz(v: Long)

    suspend fun putScopeProfile(v: String)

    suspend fun putMicGain(v: Int)
}

class SettingsStore(
    private val context: Context,
) : LoginCredentials,
    CarSettingsWriter {
    private object Keys {
        val host = stringPreferencesKey("host")
        val port = stringPreferencesKey("port")
        val afVol = intPreferencesKey("afVol")
        val micVol = intPreferencesKey("micVol")
        val micGain = intPreferencesKey("micGain")
        val scopeTheme = stringPreferencesKey("scopeTheme")
        val scopeFloor = intPreferencesKey("scopeFloor")
        val scopeCeil = intPreferencesKey("scopeCeil")

        // 频谱带宽档位（服务端 AD-025）。键名对齐手机端 Web 的 cookie
        // ft710_scopeProfile，值域对齐服务端白名单 high/mid/low。
        val scopeProfile = stringPreferencesKey("scopeProfile")
        val fftHeight = intPreferencesKey("fftHeight")
        val wfHeight = intPreferencesKey("wfHeight")
        val keepScreenOn = booleanPreferencesKey("keepScreenOn")
        val backgroundRx = booleanPreferencesKey("backgroundRx")

        // 物理 PTT（侧键/音量键/蓝牙咪）：Android 没有标准 PTT keycode，键值一律由用户「学习」得来
        val hwPttEnabled = booleanPreferencesKey("hwPttEnabled")
        val hwPttKeyCode = intPreferencesKey("hwPttKeyCode")
        val hwPttScanCode = intPreferencesKey("hwPttScanCode")
        val hwPttMode = stringPreferencesKey("hwPttMode")
        val hwPttWake = booleanPreferencesKey("hwPttWake")

        // 车机版：可学习的物理按键绑定表（JSON）与调谐步进（Hz，默认 1k）。
        val carKeys = stringPreferencesKey("carKeys")
        val carStepHz = longPreferencesKey("carStepHz")
    }

    private val ks = KeystoreCipher(context)

    override val host: Flow<String> = context.dataStore.data.map { it[Keys.host] ?: DEFAULT_HOST }
    override val port: Flow<String> = context.dataStore.data.map { it[Keys.port] ?: DEFAULT_PORT }
    val afVol: Flow<Int> = context.dataStore.data.map { it[Keys.afVol] ?: 128 }
    val micVol: Flow<Int> = context.dataStore.data.map { it[Keys.micVol] ?: 150 }
    val micGain: Flow<Int?> = context.dataStore.data.map { it[Keys.micGain] }
    val scopeTheme: Flow<String> = context.dataStore.data.map { it[Keys.scopeTheme] ?: "jet" }
    val scopeFloor: Flow<Int> = context.dataStore.data.map { it[Keys.scopeFloor] ?: 5 }
    val scopeCeil: Flow<Int> = context.dataStore.data.map { it[Keys.scopeCeil] ?: 220 }
    val scopeProfile: Flow<String> = context.dataStore.data.map { it[Keys.scopeProfile] ?: SpectrumTiers.DEFAULT }
    val fftHeight: Flow<Int> = context.dataStore.data.map { it[Keys.fftHeight] ?: 69 }
    val wfHeight: Flow<Int> = context.dataStore.data.map { it[Keys.wfHeight] ?: 81 }
    val keepScreenOn: Flow<Boolean> = context.dataStore.data.map { it[Keys.keepScreenOn] ?: true }
    val backgroundRx: Flow<Boolean> = context.dataStore.data.map { it[Keys.backgroundRx] ?: true }

    /** 车机版物理按键绑定表（见 PTT/CarKeys.kt）；坏数据一律忽略，返回空表。 */
    val carKeys: Flow<List<CarKeyBinding>> =
        context.dataStore.data.map { CarKeyMap.parse(it[Keys.carKeys]) }

    /** 车机版调谐步进（Hz）：菜单选择/持久化，硬件键步进±与主屏共用。 */
    val carStepHz: Flow<Long> = context.dataStore.data.map { it[Keys.carStepHz] ?: 1_000L }

    /** 物理 PTT 的一份完整快照（主屏/设置页/ServiceLocator 都只读这一份）。 */
    val hwPtt: Flow<HardwarePttConfig> =
        combine(
            context.dataStore.data.map { it[Keys.hwPttEnabled] ?: false },
            context.dataStore.data.map { it[Keys.hwPttKeyCode] ?: 0 },
            context.dataStore.data.map { it[Keys.hwPttScanCode] ?: 0 },
            context.dataStore.data.map { it[Keys.hwPttMode] },
            context.dataStore.data.map { it[Keys.hwPttWake] ?: true },
        ) { enabled, keyCode, scanCode, mode, wake ->
            HardwarePttConfig(enabled, keyCode, scanCode, HardwarePttMode.parse(mode), wake)
        }

    override suspend fun save(
        host: String,
        port: String,
        password: String,
    ) = withContext(Dispatchers.IO) {
        context.dataStore.edit {
            it[Keys.host] = host
            it[Keys.port] = port
        }
        ks.putSecret("password", password)
    }

    override suspend fun savedPassword(): String? = withContext(Dispatchers.IO) { ks.getSecret("password") }

    /** 退出登录时清除加密凭据（不删 host/port 与本地偏好）。 */
    suspend fun clearCredentials() = withContext(Dispatchers.IO) { ks.deleteSecret("password") }

    suspend fun putAfVol(v: Int) = edit { it[Keys.afVol] = v.coerceIn(0, 255) }

    suspend fun putMicVol(v: Int) = edit { it[Keys.micVol] = v.coerceIn(0, 400) }

    override suspend fun putMicGain(v: Int) = edit { it[Keys.micGain] = v.coerceIn(0, 100) }

    suspend fun putScopeTheme(v: String) = edit { it[Keys.scopeTheme] = v }

    suspend fun putScopeFloor(v: Int) = edit { it[Keys.scopeFloor] = v.coerceIn(0, 200) }

    suspend fun putScopeCeil(v: Int) = edit { it[Keys.scopeCeil] = v.coerceIn(50, 255) }

    /** 写入前就归一化：非法/内部档位名不落盘，否则下次启动会把垃圾值推给连接层。 */
    override suspend fun putScopeProfile(v: String) = edit { it[Keys.scopeProfile] = SpectrumTiers.normalize(v) }

    suspend fun putFftHeight(v: Int) = edit { it[Keys.fftHeight] = v.coerceIn(20, 120) }

    suspend fun putWfHeight(v: Int) = edit { it[Keys.wfHeight] = v.coerceIn(30, 200) }

    suspend fun putKeepScreenOn(v: Boolean) = edit { it[Keys.keepScreenOn] = v }

    suspend fun putBackgroundRx(v: Boolean) = edit { it[Keys.backgroundRx] = v }

    suspend fun putHwPttEnabled(v: Boolean) = edit { it[Keys.hwPttEnabled] = v }

    /** 学习到的键值；`scanCode` 只用于展示（同一 keyCode 在不同机器上可能来自不同扫描码）。 */
    suspend fun putHwPttKey(
        keyCode: Int,
        scanCode: Int,
    ) = edit {
        it[Keys.hwPttKeyCode] = keyCode
        it[Keys.hwPttScanCode] = scanCode
    }

    suspend fun putHwPttMode(v: HardwarePttMode) = edit { it[Keys.hwPttMode] = v.key }

    suspend fun putHwPttWake(v: Boolean) = edit { it[Keys.hwPttWake] = v }

    override suspend fun putCarKeys(list: List<CarKeyBinding>) = edit { it[Keys.carKeys] = CarKeyMap.toJson(list) }

    override suspend fun putCarStepHz(v: Long) = edit { it[Keys.carStepHz] = v.coerceIn(10L, 100_000L) }

    private suspend fun edit(block: (MutablePreferences) -> Unit) {
        withContext(Dispatchers.IO) { context.dataStore.edit(block) }
    }

    companion object {
        const val DEFAULT_HOST = "radio.vlsc.net"
        const val DEFAULT_PORT = "8888"
    }
}

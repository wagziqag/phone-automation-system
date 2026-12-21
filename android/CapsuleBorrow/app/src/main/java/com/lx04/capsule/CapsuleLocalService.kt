// CapsuleLocalService.kt —— 8083 本地服务：状态/场景/分句入口（Fennec kiosk 与 agent 的唯一桥）
// 借鉴：AIUI aiui.cfg 分节纪律、Web SDK avatar 动作窗、8083 /scenes、frame_start/frame_end、三态回执
// 纪律：渲染在 Fennec、能力在 agent；进程隔离；不新增 LX04 常驻（依附 capsule 已有进程）；未知一律不重放
package com.lx04.capsule

import android.util.Log
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.io.OutputStream
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

class CapsuleLocalService(private val port: Int = 8083, private val tts: SystemTtsEngine) {
    companion object { private const val TAG = "CapsuleLocalService" }
    private val pool = Executors.newFixedThreadPool(2)
    private val running = AtomicBoolean(false)
    private var server: ServerSocket? = null
    private val state = JSONObject().put("state", "idle").put("schema_version", 2)
    private val scenes = SceneConfig()
    private val audit = ArrayList<String>()

    fun start() {
        if (!running.compareAndSet(false, true)) return
        pool.execute {
            try {
                server = ServerSocket().apply { reuseAddress = true; bind(InetSocketAddress("127.0.0.1", port)) }
                Log.i(TAG, "8083 up on 127.0.0.1:$port")
                while (running.get()) {
                    val s = server!!.accept()
                    pool.execute { handle(s) }
                }
            } catch (e: Exception) { Log.w(TAG, "server stopped: ${e.message}") }
            finally { running.set(false) }
        }
    }

    private fun handle(s: Socket) {
        try {
            s.soTimeout = 3000
            val rd = BufferedReader(InputStreamReader(s.getInputStream(), Charsets.UTF_8))
            val line = rd.readLine() ?: return
            val parts = line.split(" ")
            if (parts.size < 2) return
            val (method, path) = parts[0] to parts[1].substringBefore("?")
            var len = 0
            var l: String?
            while (rd.readLine().also { l = it } != null) {
                if (l!!.isEmpty()) break
                if (l!!.startsWith("Content-Length:", true)) len = l!!.substringAfter(":").trim().toIntOrNull() ?: 0
            }
            val body = if (len > 0 && len < 1048576) { val c = CharArray(len); rd.read(c); String(c) } else ""
            val (code, out) = route(method, path, body)
            val bytes = out.toByteArray(Charsets.UTF_8)
            val os: OutputStream = s.getOutputStream()
            os.write(("HTTP/1.1 $code OK\r\nContent-Type: application/json; charset=utf-8\r\n" +
                    "Content-Length: ${bytes.size}\r\nConnection: close\r\n\r\n").toByteArray())
            os.write(bytes); os.flush()
        } catch (e: Exception) { Log.w(TAG, "handle: ${e.message}") } finally { s.close() }
    }

    private fun route(method: String, path: String, body: String): Pair<Int, String> = when (path) {
        "/status" -> 200 to state.toString()
        "/statusbar", "/modules" -> 200 to JSONObject().put("ok", true).put("schema_version", 2).toString()
        "/scenes" -> if (method == "POST") {
            // 局部覆盖单节，不影响其他节（aiui.cfg 分节纪律）
            val r = scenes.overlay(JSONObject(body))
            200 to JSONObject().put("ok", r.first).put("errors", JSONArray(r.second)).put("cfg_hash", scenes.hash()).toString()
        } else 200 to scenes.dump().toString()
        "/chunk" -> if (method == "POST") onChunk(body) else 405 to err("method")
        "/interrupt" -> { tts.interrupt(JSONObject(body).optString("session")); state.put("state", "listening")
                          200 to JSONObject().put("ok", true).toString() }
        "/toast" -> 200 to JSONObject().put("ok", true).toString()
        "/selftest" -> { val (a, b) = selfTest(); 200 to JSONObject().put("ok", a == b).put("selftest", "$a/$b").toString() }
        else -> 404 to err("not_found")
    }

    /** MI9 分句即播的唯一入口：中间文本只上屏，末帧才进 TTS 与存档 */
    private fun onChunk(body: String): Pair<Int, String> {
        return try {
            val j = JSONObject(body)
            val c = TtsChunk(
                session = j.optString("session"), reqId = j.optString("req_id"),
                status = j.optInt("status", FrameStatus.LAST), seq = j.optInt("seq"),
                text = j.optString("text"), rhy = j.optInt("rhy"),
                interactiveMode = j.optInt("interactive_mode"), audioSec = j.optInt("audio_sec"))
            if (c.session.isEmpty() || c.reqId.length != 12) return 400 to err("bad_identity")
            val v = StreamFrameGuard.guard(c)
            when (v.action) {
                FrameAction.PARTIAL_TO_UI_ONLY -> { state.put("state", "thinking").put("partial", c.text)
                    200 to JSONObject().put("ok", true).put("action", "partial_to_ui_only").toString() }
                FrameAction.FINAL_TO_TTS_AND_ARCHIVE -> {
                    if (c.interactiveMode == 1) tts.interrupt(c.session)
                    val r = tts.speakChunk(c)
                    state.put("state", "speaking").put("req_id", c.reqId)
                    audit.add("${System.currentTimeMillis()} $c.reqId ${r.name}")
                    200 to JSONObject().put("ok", true).put("action", "final_to_tts").put("tts", r.name).toString()
                }
                FrameAction.ASYNC_TASK -> 202 to JSONObject().put("ok", true).put("action", "async_task").toString()
                FrameAction.SCHEMA_ERROR -> 400 to err(v.why)
            }
        } catch (e: Exception) { 400 to err("schema_error:${e.message}") }
    }

    private fun err(m: String) = JSONObject().put("ok", false).put("error", m).toString()
    fun stop() { running.set(false); server?.close(); pool.shutdownNow() }
}

/** aiui.cfg 分节纪律：global/asr/tts/vad/kws/nlu/avatar/log 各成一节，8083 /scenes 局部覆盖 */
class SceneConfig {
    private val sections = linkedMapOf(
        "global" to JSONObject().put("cfg_hash", "987706729aaa").put("degrade", "only_down"),
        "asr" to JSONObject().put("dwa", "wpgs").put("vinfo", 0).put("hotword_max", 1024),
        "tts" to JSONObject().put("vcn", "xiaoyin").put("speed", 50).put("pitch", 50).put("rhy", 1),
        "vad" to JSONObject().put("eos_ms", 6000).put("timeout_ms", 10000).put("incomplete_timeout_ms", 10000),
        "kws" to JSONObject().put("arbitrator", "19050").put("boost", 1.5).put("threshold", 0.35),
        "nlu" to JSONObject().put("sub_scene", "cbm_v45"),
        "avatar" to JSONObject().put("width", 512).put("height", 512).put("mouth", "rhy_or_volume"),
        "log" to JSONObject().put("sample_sec", 5).put("receipt_max", 10))
    fun hash(): String = sections.values.joinToString("|") { it.toString() }.hashCode().toString(16)
    fun dump() = JSONObject().apply { sections.forEach { (k, v) -> put(k, v) }; put("cfg_hash", hash()) }
    fun overlay(j: JSONObject): Pair<Boolean, List<String>> {
        val errors = ConfigMutex.check(mapOf("dwa" to sections["asr"]?.optString("dwa"),
            "vinfo" to sections["asr"]?.optInt("vinfo"))).toMutableList()
        j.keys().forEach { k ->
            if (!sections.containsKey(k)) { errors.add("unknown_section:$k"); return@forEach }
            val o = j.optJSONObject(k) ?: return@forEach
            o.keys().forEach { f -> sections[k]!!.put(f, o.get(f)) }
        }
        // 降级只降不升：纹理 512 封顶，30fps 恒定
        if (sections["avatar"]!!.optInt("width") > 512) { sections["avatar"]!!.put("width", 512); errors.add("clamped_width_512") }
        return (errors.isEmpty()) to errors
    }
}

// CapsuleProtocols.kt —— 讯飞开放平台 + GitHub 穷举的全部可借鉴「协议/纪律」APK 侧实现
// 目标：API 27 (LX04, sdk27) 可编译；纯 Kotlin 标准库 + Android SDK，零第三方依赖、零 GPL/AGPL/LGPL。
// 纪律：不声明讯飞 AppID、不复制 .jet/.so/speaker.cfg、不逆向 MSC；只实现字段与状态机。
package com.lx04.capsule

import android.util.Log
import java.util.Locale
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec
import kotlin.math.min
import kotlin.random.Random

private const val TAG = "CapsuleProtocols"

// ─────────────────────────────────────────────────────────────
// 1. 数字人/讯飞 IAT 流式帧序（offlineAvatar.html + spark_zh_iat.html + EchoForge-ASR）
// ─────────────────────────────────────────────────────────────
object FrameStatus { const val FIRST = 0; const val MIDDLE = 1; const val LAST = 2 }

data class TtsChunk(
    val session: String,            // 同一段流式文本唯一 id；组句不按 0/1/2 且不同 session 会「口唇拉闭」
    val reqId: String,              // 12 位 hex，用后即锁；在 frame_start/frame_end/tts_duration 附参中原样返回
    val status: Int,                // 0 起始帧 / 1 中间帧 / 2 结束帧（单句固定 2）
    val seq: Int = 0,               // 0..999999（讯飞 payload.audio.seq）
    val text: String,
    val rhy: Int = 0,               // 1 = 返回拼音标注带时间，用于 l2d.mouth 查表；0 = 回落音量驱动
    val interactiveMode: Int = 0,   // 1 打断 / 0 追加（Web SDK vms_dispatch）
    val audioSec: Int = 0           // 音频时长不要超过 60 秒；超过走异步任务
)

enum class FrameAction { PARTIAL_TO_UI_ONLY, FINAL_TO_TTS_AND_ARCHIVE, ASYNC_TASK, SCHEMA_ERROR }

data class FrameVerdict(val action: FrameAction, val chunk: TtsChunk? = null, val why: String = "")

object StreamFrameGuard {
    const val MAX_AUDIO_SEC = 60
    val SEQ_RANGE = 0..999999
    private val generation = HashMap<String, Int>()

    /** 核心纪律：增量文本 ≠ 最终文本（dwa=wpgs 每次返回可能是追加也可能是替换/修正） */
    fun guard(c: TtsChunk): FrameVerdict {
        if (c.status !in 0..2) return FrameVerdict(FrameAction.SCHEMA_ERROR, why = "bad_status")
        if (c.seq !in SEQ_RANGE) return FrameVerdict(FrameAction.SCHEMA_ERROR, why = "bad_seq")
        if (c.audioSec > MAX_AUDIO_SEC) return FrameVerdict(FrameAction.ASYNC_TASK, why = "audio_over_60s")
        // EchoForge-ASR generation fence：同一 session 的帧序号必须单调，重复/乱序直接拒
        val last = generation[c.session] ?: -1
        if (c.seq <= last) return FrameVerdict(FrameAction.SCHEMA_ERROR, why = "non_monotonic_seq")
        generation[c.session] = c.seq
        if (c.interactiveMode == 1) generation.remove(c.session)   // 打断后重置版本
        return if (c.status == FrameStatus.LAST)
            FrameVerdict(FrameAction.FINAL_TO_TTS_AND_ARCHIVE, c)
        else
            FrameVerdict(FrameAction.PARTIAL_TO_UI_ONLY, c)
    }

    fun forget(session: String) { generation.remove(session) }
}

// ─────────────────────────────────────────────────────────────
// 2. 错误码根因分级 + pre/post-wire（讯飞错误码查询页 / SparkChain 18000-18200 / Failure Taxonomy）
// ─────────────────────────────────────────────────────────────
enum class RootCause { AUTH, PARAM, RESOURCE, LICENSE, ENGINE, NETWORK, RATELIMIT, UNKNOWN }
enum class WirePhase { PRE_WIRE, POST_WIRE_UNKNOWN_OUTCOME, UNKNOWN }

data class ErrorVerdict(val cause: RootCause, val retryable: Boolean, val action: String, val wire: WirePhase)

object ErrorTaxonomy {
    private val LICENSE_KEYS = listOf("11207", "11208", "11209", "11210", "11211", "11212", "18005", "18008")
    private val RESOURCE_KEYS = listOf("18102", "18104", "18105")
    private val PRE_WIRE = listOf("dns", "name or service not known", "connection refused", "econnrefused", "connect timeout")
    private val POST_WIRE = listOf("read timeout", "rst", "reset by peer", "broken pipe", "truncated", "unexpected eof")

    fun classify(code: String? = null, stderr: String = "", status: String = ""): ErrorVerdict {
        val b = ((code ?: "") + " " + stderr + " " + status).lowercase(Locale.ROOT)
        val wire = when {
            PRE_WIRE.any { it in b } -> WirePhase.PRE_WIRE
            POST_WIRE.any { it in b } -> WirePhase.POST_WIRE_UNKNOWN_OUTCOME
            else -> WirePhase.UNKNOWN
        }
        // unknown_outcome：效果可能已提交也可能没有 → 状态查询/同身份重放/对账，绝不盲重复
        if (wire == WirePhase.POST_WIRE_UNKNOWN_OUTCOME)
            return ErrorVerdict(RootCause.UNKNOWN, false, "status_lookup_or_reconcile_only", wire)
        return when {
            LICENSE_KEYS.any { it in b } -> ErrorVerdict(RootCause.LICENSE, false, "reactivation_flow", wire)
            RESOURCE_KEYS.any { it in b } -> ErrorVerdict(RootCause.RESOURCE, false, "fallback_offline", wire)
            "18007" in b -> ErrorVerdict(RootCause.AUTH, false, "fail_fast_alert", wire)
            "429" in b || "qps" in b || "ratelimit" in b -> ErrorVerdict(RootCause.RATELIMIT, true, "exp_backoff_jitter", wire)
            "18501" in b || "schema" in b -> ErrorVerdict(RootCause.PARAM, false, "schema_error", wire)
            "timeout" in b || "expired" in b -> ErrorVerdict(RootCause.NETWORK, true, "exp_backoff_jitter", wire)
            "18200" in b || "engine" in b -> ErrorVerdict(RootCause.ENGINE, true, "limited_retry_then_degrade", wire)
            else -> ErrorVerdict(RootCause.UNKNOWN, false, "reconcile_only", wire)
        }
    }
}

/** 指数退避 + 全抖动（AWS 推荐）；retry budget 约 10%，破 4.py 单 worker 的重试共振 */
object Backoff {
    const val BASE_MS = 1000L; const val MAX_MS = 8000L; const val FACTOR = 2
    fun delayMs(attempt: Int): Long {
        val cap = min(MAX_MS, BASE_MS * (1L shl (FACTOR * (attempt - 1).coerceAtLeast(0)).coerceAtMost(20)))
        return if (cap <= 0) 0 else Random.nextLong(0, cap + 1)
    }
}

/** 19998 用后即锁之上补防篡改 + 防重放（HMAC host+date+request-line 的本地等价） */
object RequestIntegrity {
    const val WINDOW_SEC = 600L
    private val seen = HashSet<String>()
    fun verify(reqId: String, issuedSec: Long, mac: String = "", secret: String = ""): Pair<Boolean, String> {
        val now = System.currentTimeMillis() / 1000L
        if (Math.abs(now - issuedSec) > WINDOW_SEC) return false to "outside_timestamp_window"
        synchronized(seen) {
            if (reqId in seen) return false to "dedup_hit"
            if (secret.isNotEmpty()) {
                val expect = hmac(secret, "$reqId|$issuedSec")
                if (expect != mac) return false to "bad_mac"
            }
            seen.add(reqId)
        }
        return true to "ok"
    }
    private fun hmac(secret: String, msg: String): String {
        val m = Mac.getInstance("HmacSHA256")
        m.init(SecretKeySpec(secret.toByteArray(), "HmacSHA256"))
        return m.doFinal(msg.toByteArray()).joinToString("") { "%02x".format(it) }
    }
}

// ─────────────────────────────────────────────────────────────
// 3. ISE 音质异常三分类 + 配置互斥 + 动作槽位 + 事件回调
// ─────────────────────────────────────────────────────────────
object QualityGate {
    const val FLOOR = 3; const val THR = 30
    fun detect(rms: Double, peak: Double): List<String> = buildList {
        if (rms < FLOOR * 2) add("volume_too_low")     // 对应 B 路线 rms=4 的假零
        if (peak >= 32767 * 0.98) add("clipping")
        if (rms in 1.0..THR.toDouble() && peak / rms.coerceAtLeast(1.0) < 2) add("low_snr")
    }
    fun confidence(anomalies: List<String>) = 1.0 - 0.25 * anomalies.size
}

object ConfigMutex {
    fun check(opts: Map<String, Any?>): List<String> = buildList {
        if (opts["dwa"] == "wpgs" && opts["vinfo"] == 1) add("dwa_wpgs_xor_vinfo")
        if (opts["esr_offline_cmd"] != true && opts["preloads"] != null) add("preloads_requires_esr_offline_cmd")
    }
}

data class SceneAction(val type: String, val value: String, val wb: Int = 0, val we: Int = 0)
object Events { const val FRAME_START = "frame_start"; const val FRAME_END = "frame_end"; const val TTS_DURATION = "tts_duration" }

/** 三态回执：绝不返回 void 假装成功 */
enum class TriState { OK, NOT_READY, FAILED, TIMEOUT, EXPIRED, SCHEMA_ERROR, DEDUP_SKIPPED }

fun selfTest(): Pair<Int, Int> {
    var ok = 0; var total = 0
    fun ck(c: Boolean) { total++; if (c) ok++ }
    ck(StreamFrameGuard.guard(TtsChunk("s", "r".repeat(12), 1, 5, "中间")).action == FrameAction.PARTIAL_TO_UI_ONLY)
    ck(StreamFrameGuard.guard(TtsChunk("s", "r".repeat(12), 2, 6, "最终")).action == FrameAction.FINAL_TO_TTS_AND_ARCHIVE)
    ck(StreamFrameGuard.guard(TtsChunk("s", "r".repeat(12), 1, 4, "乱序")).action == FrameAction.SCHEMA_ERROR)
    ck(ErrorTaxonomy.classify("11210").cause == RootCause.LICENSE)
    ck(ErrorTaxonomy.classify("429").retryable)
    ck(ErrorTaxonomy.classify(stderr = "Connection reset by peer").wire == WirePhase.POST_WIRE_UNKNOWN_OUTCOME)
    ck(!ErrorTaxonomy.classify(stderr = "Connection reset by peer").retryable)
    ck(ErrorTaxonomy.classify(stderr = "Connection refused").wire == WirePhase.PRE_WIRE)
    ck(Backoff.delayMs(1) in 0..Backoff.MAX_MS)
    ck(RequestIntegrity.verify("a".repeat(12), System.currentTimeMillis() / 1000).first)
    ck(!RequestIntegrity.verify("a".repeat(12), System.currentTimeMillis() / 1000).first)
    ck("volume_too_low" in QualityGate.detect(4.0, 82.0))
    ck(ConfigMutex.check(mapOf("dwa" to "wpgs", "vinfo" to 1)).size == 1)
    Log.i(TAG, "[SELFTEST] $ok/$total")
    return ok to total
}

// SystemTtsEngine.kt —— 标准 TextToSpeech 系统路由（讯飞语记 com.iflytek.vflynote）
// 借鉴：讯飞语记 TtsService（android.intent.action.TTS_SERVICE）+ sanotts-android 的「按句切分、段间检查 stop」
// 纪律：走 framework 绑定，不进 MSC 授权校验链；不声明 AppID、不复制 .so/.jet；三态返回不静默降级。
package com.lx04.capsule

import android.content.Context
import android.os.Bundle
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.util.Log
import java.util.Locale

class SystemTtsEngine(ctx: Context) : TextToSpeech.OnInitListener {
    companion object {
        private const val TAG = "SystemTtsEngine"
        const val ENGINE = "com.iflytek.vflynote"   // 留空则走 tts_default_synth（真机已指向它）
        const val MAX_TEXT_BYTES = 8192            // 讯飞单次合成 ≤8192B
    }
    private val app = ctx.applicationContext
    private val tts = TextToSpeech(app, this, ENGINE)
    private var ready = false
    private var pendingStop = false
    val sink: MutableList<String> = ArrayList()   // 审计：frame_start / frame_end / tts_duration

    override fun onInit(status: Int) {
        if (status != TextToSpeech.SUCCESS) { ready = false; Log.w(TAG, "init failed $status"); return }
        val r = tts.setLanguage(Locale.CHINESE)
        if (r == TextToSpeech.LANG_MISSING_DATA || r == TextToSpeech.LANG_NOT_SUPPORTED) {
            ready = false; Log.w(TAG, "lang unavailable $r"); return   // 显式失败，不吞异常
        }
        tts.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(utteranceId: String?) { sink.add("${Events.FRAME_START}:$utteranceId") }
            override fun onDone(utteranceId: String?) { sink.add("${Events.FRAME_END}:$utteranceId") }
            @Deprecated("API 21+ 用 onDone") override fun onError(utteranceId: String?) { sink.add("error:$utteranceId") }
            override fun onError(utteranceId: String?, errorCode: Int) { sink.add("error:$utteranceId/$errorCode") }
        })
        ready = true; Log.i(TAG, "tts ready engine=$ENGINE")
    }

    /** 分句即播：一次一块；每块前检查 pendingStop（对应 interactive_mode=1 与 sanotts 段间 stop） */
    fun speakChunk(c: TtsChunk): TriState {
        if (!ready) return TriState.NOT_READY
        if (c.text.isEmpty() || c.text.toByteArray().size > MAX_TEXT_BYTES) return TriState.SCHEMA_ERROR
        if (pendingStop) { pendingStop = false; return TriState.OK }   // 已打断，本块不再发声
        val b = Bundle().apply { putInt(TextToSpeech.Engine.KEY_PARAM_STREAM, 3) }
        val r = tts.speak(c.text, TextToSpeech.QUEUE_FLUSH, b, c.reqId)
        return if (r == TextToSpeech.SUCCESS) TriState.OK else TriState.FAILED
    }

    /** 打断链：停播 + 清缓冲 + 标记，配合 StreamFrameGuard.forget(session) */
    fun interrupt(session: String = "") : TriState {
        pendingStop = true
        if (session.isNotEmpty()) StreamFrameGuard.forget(session)
        return if (tts.stop() == TextToSpeech.SUCCESS) TriState.OK else TriState.FAILED
    }

    fun isSpeaking() = tts.isSpeaking()
    fun destroy() { tts.stop(); tts.shutdown(); sink.clear() }
}

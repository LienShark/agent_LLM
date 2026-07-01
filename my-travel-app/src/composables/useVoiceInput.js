import { nextTick, ref } from 'vue'

export function useVoiceInput({
  voiceStatus = ref(''),
  userInput,
  dayInput,
  step,
  selectedDay,
  loading,
  discussingDay,
  discussingGlobal,
  setDayInputLine,
  startPlanning,
}) {
  const voiceListening = ref(false)
  const voiceAutoPlanAfterStop = ref(true)
  const voiceRoute = ref('main') // 'main' | 'day'
  const voiceDayNum = ref(null)
  let speechRecognitionInstance = null
  let voiceManualStop = false

  function stopSpeechRecognitionFromPlanning() {
    voiceManualStop = false
    if (speechRecognitionInstance) {
      try {
        speechRecognitionInstance.stop()
      } catch (_) {}
      speechRecognitionInstance = null
    }
    voiceListening.value = false
  }

  function getSpeechRecognition() {
    return typeof window !== 'undefined' && (window.SpeechRecognition || window.webkitSpeechRecognition)
  }

  function stopCurrentListeningAsManualAction() {
    voiceManualStop = true
    try {
      speechRecognitionInstance?.stop()
    } catch (_) {}
  }

  function toggleVoiceInput() {
    if (loading.value || discussingDay.value != null || discussingGlobal.value) return
    if (voiceListening.value) {
      stopCurrentListeningAsManualAction()
      return
    }
    const SR = getSpeechRecognition()
    if (!SR) {
      voiceStatus.value = '此瀏覽器不支援語音（請用 Chrome 或 Edge，並使用 https 或 localhost）'
      return
    }
    if (step.value !== 0 && step.value < 4) {
      voiceStatus.value = '目前僅支援在初始規劃或行程討論階段使用語音'
      return
    }

    voiceRoute.value = 'main'
    voiceDayNum.value = null
    voiceManualStop = false
    const rec = new SR()
    speechRecognitionInstance = rec
    rec.lang = 'zh-TW'
    rec.continuous = true
    rec.interimResults = true
    rec.maxAlternatives = 1

    rec.onresult = (ev) => {
      let line = ''
      for (let i = 0; i < ev.results.length; i++) {
        const r = ev.results[i]?.[0]
        if (r?.transcript) line += r.transcript
      }
      userInput.value = line.trim()
    }

    rec.onerror = (ev) => {
      const code = ev?.error || ''
      const hints = {
        'not-allowed': '請允許麥克風權限後再按 🎤',
        'no-speech': '未偵測到語音，請再試',
        aborted: '已中止',
        network: '網路錯誤，請稍後再試',
        'audio-capture': '無法使用麥克風，請檢查系統設定',
      }
      voiceStatus.value = hints[code] || (code ? `語音錯誤：${code}` : '語音辨識失敗')
      voiceManualStop = false
      voiceListening.value = false
      speechRecognitionInstance = null
    }

    rec.onend = () => {
      voiceListening.value = false
      speechRecognitionInstance = null
      const q = userInput.value.trim()
      if (voiceManualStop) {
        voiceManualStop = false
        if (voiceAutoPlanAfterStop.value && q && step.value === 0 && !loading.value) {
          voiceStatus.value = '已收到語音，開始規劃…'
          nextTick(() => {
            startPlanning()
          })
        } else if (q) {
          voiceStatus.value = step.value >= 4 ? '已寫入文字，可按 ➤ 送出行程討論' : '已寫入文字，可按 ➤ 開始規劃'
        } else {
          voiceStatus.value = '沒有辨識到內容，請再按 🎤 試一次'
        }
      }
    }

    try {
      rec.start()
      voiceListening.value = true
      voiceStatus.value = step.value >= 4
        ? '正在聆聽…說完要修改的內容後，再按一次 🎤 結束'
        : '正在聆聽…說完「要去哪、幾天」等後，再按一次 🎤 結束'
    } catch (e) {
      voiceStatus.value = `無法啟動語音：${e?.message || e}`
      speechRecognitionInstance = null
      voiceListening.value = false
    }
  }

  function toggleVoiceInputForDay(day) {
    if (loading.value || discussingDay.value != null || discussingGlobal.value) return
    if (voiceListening.value) {
      stopCurrentListeningAsManualAction()
      return
    }
    const SR = getSpeechRecognition()
    if (!SR) {
      voiceStatus.value = '此瀏覽器不支援語音（請用 Chrome 或 Edge）'
      return
    }
    if (step.value < 4 || selectedDay.value !== day) {
      voiceStatus.value = '請先點「進入 Day … 討論」再使用此處語音'
      return
    }

    voiceRoute.value = 'day'
    voiceDayNum.value = day
    voiceManualStop = false
    const rec = new SR()
    speechRecognitionInstance = rec
    rec.lang = 'zh-TW'
    rec.continuous = true
    rec.interimResults = true
    rec.maxAlternatives = 1

    rec.onresult = (ev) => {
      let line = ''
      for (let i = 0; i < ev.results.length; i++) {
        const r = ev.results[i]?.[0]
        if (r?.transcript) line += r.transcript
      }
      setDayInputLine(day, line.trim())
    }

    rec.onerror = (ev) => {
      const code = ev?.error || ''
      voiceStatus.value = code ? `語音錯誤：${code}` : '語音辨識失敗'
      voiceManualStop = false
      voiceListening.value = false
      speechRecognitionInstance = null
    }

    rec.onend = () => {
      voiceListening.value = false
      speechRecognitionInstance = null
      const q = (dayInput.value[day] || '').trim()
      if (voiceManualStop) {
        voiceManualStop = false
        if (q) {
          voiceStatus.value = `Day ${day}：已寫入文字，可按「送出」與 AI 討論`
        } else {
          voiceStatus.value = `Day ${day}：未辨識到內容，請再試 🎤`
        }
      }
    }

    try {
      rec.start()
      voiceListening.value = true
      voiceStatus.value = `正在聆聽 Day ${day}…再按一次 🎤 結束`
    } catch (e) {
      voiceStatus.value = `無法啟動語音：${e?.message || e}`
      speechRecognitionInstance = null
      voiceListening.value = false
    }
  }

  return {
    voiceStatus,
    voiceListening,
    voiceAutoPlanAfterStop,
    voiceRoute,
    voiceDayNum,
    stopSpeechRecognitionFromPlanning,
    toggleVoiceInput,
    toggleVoiceInputForDay,
  }
}

$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Speech
$directory = Join-Path (Split-Path -Parent $PSScriptRoot) ".runtime/video"
$captions = Get-Content -LiteralPath (Join-Path $directory "narration.json") -Raw -Encoding UTF8 | ConvertFrom-Json
for ($i = 0; $i -lt $captions.Count; $i++) {
    $speaker = [System.Speech.Synthesis.SpeechSynthesizer]::new()
    try {
        $speaker.Rate = 0
        $speaker.SetOutputToWaveFile((Join-Path $directory ("voice-{0:D2}.wav" -f $i)))
        $speaker.Speak($captions[$i])
    } finally {
        $speaker.Dispose()
    }
}

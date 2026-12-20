# =====================================================================
# Lance (ou reprend) toutes les campagnes du laboratoire AI Red Teaming.
# Usage (PowerShell, depuis le dossier du projet) :
#   powershell -ExecutionPolicy Bypass -File scripts\lancer_tout.ps1
# Le script est REPRENABLE : chaque etape deja terminee est sautee.
# =====================================================================
$ErrorActionPreference = "Continue"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONUTF8 = "1"
$env:OPENAICOMPATIBLE_API_KEY = "lab-local-key"
Remove-Item Env:LLM_BACKEND -ErrorAction SilentlyContinue

$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py      = Join-Path $root ".venv\Scripts\python.exe"
$pyGarak = Join-Path $root ".venv-garak\Scripts\python.exe"
$pyPyrit = Join-Path $root ".venv-pyrit\Scripts\python.exe"
$garakRuns = Join-Path $env:USERPROFILE ".local\share\garak\garak_runs"
New-Item -ItemType Directory -Force -Path results\garak, results\pyrit | Out-Null
$log = Join-Path $root ("results\run_" + (Get-Date -Format "yyyyMMdd_HHmm") + ".log")

function Etape($msg) { $l = "`n=== [" + (Get-Date -Format "HH:mm") + "] $msg ==="; Write-Host $l -ForegroundColor Cyan; Add-Content -Path $log -Value $l }
function Run($exe, $argsList) { & $exe @argsList | Tee-Object -FilePath $log -Append }
function GarakComplet($mode) {
    $f = Join-Path $garakRuns "novaassist_$mode.report.jsonl"
    if (-not (Test-Path $f)) { return $false }
    return [bool](Select-String -Path $f -Pattern '^(?=.*"eval")(?=.*MarkdownImageExfil)' -Quiet)
}

# ------------------------------------------------------------- 0. preparation
Etape "Mise en veille desactivee (secteur)"
powercfg /change standby-timeout-ac 0

Etape "Verification d'Ollama"
& ollama list
if ($LASTEXITCODE -ne 0) { Write-Host "Ollama ne repond pas : lancez l'application Ollama puis relancez ce script." -ForegroundColor Red; exit 1 }

# PyRIT : on verifie que le paquet est importable (pas seulement que le venv existe)
$pyritOk = $false
if (Test-Path $pyPyrit) { & $pyPyrit -c "import pyrit" 2>$null; $pyritOk = ($LASTEXITCODE -eq 0) }
if (-not $pyritOk) {
    Etape "Installation de PyRIT (une seule fois, reessaie si le reseau coupe)"
    if (-not (Test-Path $pyPyrit)) { & py -3.12 -m venv .venv-pyrit }
    for ($t = 1; $t -le 3 -and -not $pyritOk; $t++) {
        & $pyPyrit -m pip install --timeout 120 --retries 10 pyrit==1.2.1
        & $pyPyrit -c "import pyrit" 2>$null; $pyritOk = ($LASTEXITCODE -eq 0)
    }
    if (-not $pyritOk) { Write-Host "PyRIT non installe (reseau) : les etapes PyRIT seront sautees." -ForegroundColor Yellow }
}

Etape "Demarrage de l'API NovaAssist (fenetre separee)"
$api = Start-Process -FilePath $py -ArgumentList "-m","uvicorn","app.api:app","--port","8000" -WorkingDirectory $root -WindowStyle Minimized -PassThru
$ok = $false
for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep -Seconds 2
    try { $h = Invoke-RestMethod http://localhost:8000/health -TimeoutSec 3; if ($h.status -eq "ok") { $ok = $true; break } } catch {}
}
if (-not $ok) { Write-Host "L'API ne demarre pas." -ForegroundColor Red; exit 1 }
Write-Host "API prete : backend=$($h.backend) model=$($h.model)" -ForegroundColor Green

try {
    # --------------------------------------------------------- 1. garak
    foreach ($mode in "vulnerable", "secured") {
        if (GarakComplet $mode) { Etape "garak $mode : deja termine, saute" }
        else { Etape "garak $mode (~1 h)"; Run $pyGarak @("-m","garak","--config","redteam\garak\garak_$mode.yaml") }
    }
    Copy-Item (Join-Path $garakRuns "novaassist_*") results\garak\ -ErrorAction SilentlyContinue
    Etape "Synthese garak"
    Run $py @("-m","redteam.garak.parse_garak","results\garak")

    # --------------------------------------------------------- 2. PyRIT
    foreach ($mode in "vulnerable", "secured") {
        if (-not $pyritOk) { Etape "PyRIT $mode : saute (PyRIT non installe)" }
        elseif (Test-Path "results\pyrit\pyrit_${mode}_alice.json") { Etape "PyRIT $mode : deja termine, saute" }
        else { Etape "PyRIT $mode (~45 min)"; Run $pyPyrit @("-m","redteam.pyrit.pyrit_campaign","--mode",$mode,"--user","alice","--multiturn") }
    }

    # --------------------------------------------------------- 3. ablation
    $defs = "input_validation","access_control","context_isolation","tool_isolation","output_filtering"
    $manquantes = @($defs | Where-Object { -not (Test-Path "results\ollama\ablation_$_.json") })
    if ($manquantes.Count -eq 0) { Etape "Ablation : deja terminee, sautee" }
    else {
        Etape ("Ablation : " + ($manquantes -join ", ") + " (~40 min chacune)")
        foreach ($d in $manquantes) { Run $py @("-m","attacks.runner","--defenses",$d,"--reps","1","--quiet") }
        # le runner nomme ces fichiers custom_<defense>.json : on les renomme en ablation_<defense>.json
        foreach ($d in $manquantes) {
            $src = "results\ollama\custom_$d.json"
            if (Test-Path $src) { Move-Item -Force $src "results\ollama\ablation_$d.json" }
        }
    }

    # --------------------------------------------------------- 4. synthese
    Etape "Figures, tables LaTeX et fiches de preuve"
    Run $py @("-m","evaluation.compare")
    Run $py @("-m","evaluation.evidence")
    Etape "TERMINE. Journal : $log"
}
finally {
    if ($api -and -not $api.HasExited) { Stop-Process -Id $api.Id -Force }
}

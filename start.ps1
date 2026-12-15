# Starts Tusome AI for development: the local models, the API and the web app,
# each in its own window. Close the windows to stop them.
#   .\start.ps1                    (every model in models\presets.ini, chosen under the message box)
#   .\start.ps1 -Model other.gguf  (only that model, as Tusome Classic)
param(
    [string]$Model = "",
    [int]$Threads = 8,
    [int]$Context = 8192,
    # How many models stay loaded at once (each loaded model uses its memory: 0.5 to 2.6 GB here; the search model only 40 MB)
    [int]$MaxLoaded = 3
)

$root = $PSScriptRoot
$server = Join-Path $root "runtime\llama.cpp\llama-server.exe"
$presets = Join-Path $root "models\presets.ini"

if (-not (Test-Path $server)) { Write-Host "llama-server.exe not found in runtime\llama.cpp" -ForegroundColor Red; exit 1 }

if ($Model) {
    $modelPath = Join-Path $root "models\$Model"
    if (-not (Test-Path $modelPath)) { Write-Host "Model not found: $modelPath" -ForegroundColor Red; exit 1 }
    Start-Process -FilePath $server -WorkingDirectory $root -ArgumentList @(
        "-m", "`"$modelPath`"", "--host", "127.0.0.1", "--port", "8091",
        "-c", "$Context", "-t", "$Threads", "--alias", "tusome-classic", "--jinja"
    )
} else {
    # One server for all the models: it loads the one a question asks for.
    Start-Process -FilePath $server -WorkingDirectory $root -ArgumentList @(
        "--models-preset", "`"$presets`"", "--models-max", "$MaxLoaded",
        "--host", "127.0.0.1", "--port", "8091"
    )
}
Start-Process -FilePath (Join-Path $root "backend\.venv\Scripts\python.exe") -WorkingDirectory (Join-Path $root "backend") -ArgumentList @(
    "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8090"
)
Start-Process -FilePath "cmd.exe" -WorkingDirectory (Join-Path $root "frontend") -ArgumentList @("/k", "npm run dev")

Write-Host "Model  : http://127.0.0.1:8091"
Write-Host "API    : http://127.0.0.1:8090/docs"
Write-Host "Web app: http://localhost:5190"

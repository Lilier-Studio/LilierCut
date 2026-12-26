param([ValidateSet("setup","test","run","agent","build","portable","bench","research","interop","native")][string]$Task="run", [switch]$OfficialArtwork, [switch]$SystemVC)
# Keep -SystemVC for older build commands. Both editions now use it by default.
if ($SystemVC -and $Task -ne "portable") {throw "-SystemVC requires portable"}
$ErrorActionPreference="Stop"
Set-Location $PSScriptRoot
$python=".venv/Scripts/python.exe"
function Invoke-CheckedPython {
 & $python @args
 if ($LASTEXITCODE) {throw "Python failed $LASTEXITCODE"}
}
if($Task -eq "setup"){
 if(!(Test-Path $python)){python -m venv .venv}
 Invoke-CheckedPython -m pip install -r requirements.txt
 & "$PSScriptRoot/lilier.ps1" native
 if(!(Get-Command ffmpeg -ErrorAction SilentlyContinue)){winget install --id Gyan.FFmpeg -e; if($LASTEXITCODE){throw "FFmpeg installation failed"}}
 return
}
New-Item -ItemType Directory -Force .lab|Out-Null
switch($Task){
 native {
   $compiler=".lab/aex-dev/compiler/ziglang/zig.exe"
   if(!(Test-Path $compiler)){
     Invoke-CheckedPython -m pip install --target .lab/aex-dev/compiler --only-binary=:all: --no-deps ziglang==0.13.0
   }
   New-Item -ItemType Directory -Force build/native | Out-Null
   $env:ZIG_LOCAL_CACHE_DIR="$PWD/.lab/aex-dev/zig-cache"
   $env:ZIG_GLOBAL_CACHE_DIR="$PWD/.lab/aex-dev/zig-global"
   & $compiler cc -target x86_64-windows-gnu -shared -fno-exceptions -fno-rtti -O2 -g0 -lbcrypt native/aex.cpp -o build/native/lilier_aex.dll
   if ($LASTEXITCODE) {throw "AEX build failed $LASTEXITCODE"}
   & $compiler cc -target x86_64-windows-gnu -shared -fno-exceptions -fno-rtti -O2 -g0 native/frames.cpp -o build/native/lilier_frames.dll
   if ($LASTEXITCODE) {throw "Frame processor build failed $LASTEXITCODE"}
 }
 interop {
   $extra=".lab/interop-env/Scripts/python.exe"
   if(!(Test-Path -LiteralPath $extra)){ Invoke-CheckedPython -m venv .lab/interop-env }
   & $extra -m pip install --only-binary=:all: -r requirements-interop.txt
   if ($LASTEXITCODE) {throw "Interop setup failed $LASTEXITCODE"}
   & $extra -X utf8 test_interop.py
   if ($LASTEXITCODE) {throw "Interop tests failed $LASTEXITCODE"}
 }
 run {Invoke-CheckedPython app.py}
 agent {
   if ($MyInvocation.ExpectingInput) {
     $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
     $input | & $python -X utf8 lilier_agent.py @args
   } else {
     & $python -X utf8 lilier_agent.py @args
   }
   if ($LASTEXITCODE) {exit $LASTEXITCODE}
 }
 test {
       Invoke-CheckedPython test_distribution.py
       Invoke-CheckedPython test_source_launch.py
       if(!(Test-Path -LiteralPath "build/native/lilier_frames.dll")){ & "$PSScriptRoot/lilier.ps1" native }
       Invoke-CheckedPython test.py;Invoke-CheckedPython test_edit.py;Invoke-CheckedPython smoke.py;Invoke-CheckedPython test_workspace.py;Invoke-CheckedPython test_v03.py;Invoke-CheckedPython test_v031.py;Invoke-CheckedPython test_v032.py;Invoke-CheckedPython test_v033.py;Invoke-CheckedPython test_v034.py;Invoke-CheckedPython test_v035.py;Invoke-CheckedPython test_v036.py;Invoke-CheckedPython test_v037.py;Invoke-CheckedPython test_v038.py;Invoke-CheckedPython test_v039.py;Invoke-CheckedPython test_v0310.py;Invoke-CheckedPython test_v0311.py;Invoke-CheckedPython test_v0312.py;Invoke-CheckedPython test_v0313.py;Invoke-CheckedPython test_precision.py;Invoke-CheckedPython test_effect_keys.py
       Invoke-CheckedPython test_paste_effects.py
       Invoke-CheckedPython test_cut_modes.py
       Invoke-CheckedPython test_shortcuts.py
       Invoke-CheckedPython test_layers.py
       Invoke-CheckedPython test_studio.py
       Invoke-CheckedPython test_launch.py
       Invoke-CheckedPython test_creative.py
       Invoke-CheckedPython test_live.py
       Invoke-CheckedPython test_search_seek.py
       Invoke-CheckedPython test_aex.py
       Invoke-CheckedPython test_compositing.py
       Invoke-CheckedPython test_audio_text.py;Invoke-CheckedPython test_finishing.py}
 {$_ -in "build","portable"} {
   & "$PSScriptRoot/lilier.ps1" native
   Invoke-CheckedPython -m compileall -q app.py core.py
   if ((& $python -m PyInstaller --version 2>$null) -ne '6.22.3') {
     Invoke-CheckedPython -m pip install pyinstaller==6.22.3
   }
   $outputOptions = @()
   if ($Task -eq "portable") {
     $stage = Join-Path $PSScriptRoot ".lab/portable-build"
     $outputOptions = @("--distpath", "$stage/dist", "--workpath", "$stage/work", "--specpath", $PSScriptRoot)
   }
   $artwork = @("--add-data", "assets/credits/lilier.svg;assets/credits")
   $edition = "Community"
   $launchFiles = @("portrait.jpg")
   if ($OfficialArtwork) {
     $edition = "Official"
     $launchFiles += "company.png"
   }
   foreach ($file in $launchFiles) {
     if (!(Test-Path -LiteralPath "assets/launch/$file" -PathType Leaf)) {
       throw "Missing $edition artwork: $file"
     }
     $artwork += @("--add-data", "assets/launch/$file;assets/launch")
   }
   if ($Task -eq "build") {
     foreach ($file in "LICENSE","BRAND.md","THIRD_PARTY_NOTICES.md") {
       $artwork += @("--add-data", "$file;.")
     }
     $artwork += @("--add-data", "legal;licenses")
   }
   Invoke-CheckedPython -m PyInstaller --noconfirm @outputOptions --collect-all av --collect-data cv2 --collect-all onnxruntime --collect-all glcontext --add-binary "build/native/lilier_frames.dll;." --add-binary "build/native/lilier_aex.dll;." @artwork --windowed --onedir --name LilierCut app.py
   if ($Task -eq "portable") {
     Invoke-CheckedPython -X utf8 portable_build.py $edition --system-vc
     Invoke-CheckedPython -X utf8 test_portable.py $edition --system-vc
   }
 }
 bench {foreach($script in "hardware","bench","live","low"){Invoke-CheckedPython "$script.py"}}
 research {foreach($url in Get-Content repos.txt){$name=Split-Path $url -Leaf;if(!(Test-Path ".lab/$name/.git")){git clone --depth 1 $url ".lab/$name" 2> ".lab/$name.log"}}}
}



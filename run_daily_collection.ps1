$ErrorActionPreference = "Stop"

$programDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = "python"

Set-Location $programDir
& $python daily_collector.py --once

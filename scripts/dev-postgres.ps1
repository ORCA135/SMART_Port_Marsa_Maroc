<#
.SYNOPSIS
  Run a private PostgreSQL cluster for development/tests without Docker.

.DESCRIPTION
  Uses the binaries of any local PostgreSQL installation (initdb, pg_ctl, createdb)
  to create an ISOLATED cluster in ./data/postgres on its own port. Existing
  clusters/services are never touched. Authentication is "trust" on 127.0.0.1 only:
  development use exclusively.

.EXAMPLE
  .\scripts\dev-postgres.ps1 -Action init  -PgBin "C:\Program Files\PostgreSQL\16\bin"
  .\scripts\dev-postgres.ps1 -Action start -PgBin "C:\Program Files\PostgreSQL\16\bin"
  .\scripts\dev-postgres.ps1 -Action status -PgBin "..."
  .\scripts\dev-postgres.ps1 -Action stop  -PgBin "..."

  Then: DATABASE_URL=postgresql+psycopg://smartport@127.0.0.1:54329/smartport
        TEST_POSTGRES_URL=postgresql+psycopg://smartport@127.0.0.1:54329/smartport_test
#>
param(
    [Parameter(Mandatory = $true)][ValidateSet("init", "start", "stop", "status")][string]$Action,
    [Parameter(Mandatory = $true)][string]$PgBin,
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data\postgres"),
    [int]$Port = 54329,
    [string]$User = "smartport"
)

$ErrorActionPreference = "Stop"
$initdb = Join-Path $PgBin "initdb.exe"
$pgctl = Join-Path $PgBin "pg_ctl.exe"
$createdb = Join-Path $PgBin "createdb.exe"
foreach ($exe in $initdb, $pgctl, $createdb) {
    if (-not (Test-Path $exe)) { throw "Not found: $exe (check -PgBin)" }
}
$DataDir = [IO.Path]::GetFullPath($DataDir)
$log = Join-Path (Split-Path $DataDir) "postgres.log"

function Start-Cluster {
    # pg_ctl keeps the console handles open on Windows: start it detached.
    Start-Process -FilePath $pgctl -WindowStyle Hidden -ArgumentList @(
        "-D", "`"$DataDir`"", "-l", "`"$log`"", "-o", "`"-p $Port -h 127.0.0.1`"", "start"
    ) | Out-Null
    for ($i = 0; $i -lt 30; $i++) {
        & $pgctl -D $DataDir status *> $null
        if ($LASTEXITCODE -eq 0) { Write-Output "PostgreSQL running on 127.0.0.1:$Port"; return }
        Start-Sleep -Milliseconds 500
    }
    throw "PostgreSQL did not start; see $log"
}

switch ($Action) {
    "init" {
        if (Test-Path (Join-Path $DataDir "PG_VERSION")) { throw "Cluster already exists in $DataDir" }
        New-Item -ItemType Directory -Force $DataDir | Out-Null
        & $initdb -D $DataDir -U $User --auth=trust -E UTF8 --locale=C | Out-Null
        Start-Cluster
        & $createdb -h 127.0.0.1 -p $Port -U $User smartport
        & $createdb -h 127.0.0.1 -p $Port -U $User smartport_test
        Write-Output "Created databases 'smartport' and 'smartport_test'."
    }
    "start" { Start-Cluster }
    "stop" { & $pgctl -D $DataDir stop -m fast }
    "status" { & $pgctl -D $DataDir status }
}

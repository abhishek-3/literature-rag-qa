# One-time setup for the Word add-in. Run it yourself (it changes two settings for YOUR user account only):
#  1. Trusts the local HTTPS certificate "Reference Tracker Local CA" (Windows will ask you to confirm).
#     The certificate is restricted (name-constrained) to localhost / 127.0.0.1 only, and its signing key was
#     discarded after creation, so it cannot be used to impersonate any other website.
#  2. Registers the add-in manifest with Word (HKCU\Software\Microsoft\Office\16.0\WEF\Developer).
# To undo: run this script with -Uninstall.
param([switch]$Uninstall)
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$ca = Join-Path $root "data\certs\ca.crt"
$manifest = Join-Path $root "addin\manifest.xml"
$key = "HKCU:\Software\Microsoft\Office\16.0\WEF\Developer"

if ($Uninstall) {
    Get-ChildItem Cert:\CurrentUser\Root | Where-Object { $_.Subject -eq "CN=Reference Tracker Local CA" } | Remove-Item
    if (Test-Path $key) { Remove-ItemProperty -Path $key -Name "6d1f3a52-8c0e-4b7a-9f2e-3b5c7d9a1e44" -ErrorAction SilentlyContinue }
    Write-Host "Removed certificate trust and add-in registration."
    return
}
if (-not (Test-Path $ca)) { & (Join-Path $root ".venv\Scripts\python.exe") (Join-Path $root "server\certs.py") | Out-Null }
if (-not (Test-Path $ca)) { Write-Host "Could not create the certificate."; return }
Import-Certificate -FilePath $ca -CertStoreLocation Cert:\CurrentUser\Root | Out-Null
if (-not (Test-Path $key)) { New-Item -Path $key -Force | Out-Null }
New-ItemProperty -Path $key -Name "6d1f3a52-8c0e-4b7a-9f2e-3b5c7d9a1e44" -Value $manifest -PropertyType String -Force | Out-Null
Write-Host "Done. Close and reopen Word. Then: References tab -> 'Find References'."

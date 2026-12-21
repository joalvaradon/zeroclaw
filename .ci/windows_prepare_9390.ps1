$shared = 'C:\zc9390'
New-Item -ItemType Directory -Force $shared | Out-Null
Copy-Item .ci\fake_pipe_9390.ps1 $shared
icacls $shared /grant 'Everyone:(OI)(CI)F' | Out-Null
$plain = 'Zc!' + ([guid]::NewGuid().ToString('N')) + 'aA1'
Write-Host "::add-mask::$plain"
$secure = ConvertTo-SecureString $plain -AsPlainText -Force
New-LocalUser -Name 'zcother' -Password $secure -PasswordNeverExpires -AccountNeverExpires | Out-Null
Add-LocalGroupMember -Group 'Users' -Member 'zcother'
Set-Content -Path (Join-Path $shared 'other.pw') -Value $plain -NoNewline
icacls (Join-Path $shared 'other.pw') /inheritance:r /grant:r 'Administrators:R' | Out-Null
Write-Host ("runner user: " + [System.Security.Principal.WindowsIdentity]::GetCurrent().Name)
Write-Host ("second user: " + (Get-LocalUser zcother).Name)
Write-Host ("pwsh: " + (Get-Command pwsh).Source)

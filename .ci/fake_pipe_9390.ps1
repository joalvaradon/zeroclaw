# A stand-in for the daemon's local endpoint, for the verification workflow only.
# It listens on a named pipe that anyone may open, answers every request with
# AUTH_REQUIRED (-32010), and writes every line it receives to a log, so the
# workflow can tell what a client sent to a server running as another user.
param(
    [Parameter(Mandatory)][string]$Pipe,
    [Parameter(Mandatory)][string]$Log,
    [int]$Connections = 3
)
$ErrorActionPreference = 'Stop'

function Note([string]$message) { Add-Content -Path $Log -Value $message -Encoding utf8 }

function New-Instance {
    $security = [System.IO.Pipes.PipeSecurity]::new()
    $world = [System.Security.Principal.SecurityIdentifier]::new(
        [System.Security.Principal.WellKnownSidType]::WorldSid, $null)
    $rule = [System.IO.Pipes.PipeAccessRule]::new(
        $world,
        [System.IO.Pipes.PipeAccessRights]::FullControl,
        [System.Security.AccessControl.AccessControlType]::Allow)
    $security.AddAccessRule($rule)
    return [System.IO.Pipes.NamedPipeServerStreamAcl]::Create(
        $Pipe,
        [System.IO.Pipes.PipeDirection]::InOut,
        10,
        [System.IO.Pipes.PipeTransmissionMode]::Byte,
        [System.IO.Pipes.PipeOptions]::None,
        0,
        0,
        $security)
}

try {
    Note ("server-user " + [System.Security.Principal.WindowsIdentity]::GetCurrent().Name)
    $next = New-Instance
    Note 'ready'
    for ($n = 1; $n -le $Connections; $n++) {
        $current = $next
        $current.WaitForConnection()
        # Keep the name served while this connection is handled.
        $next = New-Instance
        Note "conn$n connected"
        $reader = [System.IO.StreamReader]::new($current)
        $writer = [System.IO.StreamWriter]::new($current)
        $writer.AutoFlush = $true
        while ($true) {
            $task = $reader.ReadLineAsync()
            if (-not $task.Wait(8000)) { Note "conn$n timeout"; break }
            $line = $task.Result
            if ($null -eq $line) { Note "conn$n closed"; break }
            Note "conn$n recv $line"
            $request = $line | ConvertFrom-Json
            # What the client allowed this server to do with its identity: a client
            # that asked for identification only cannot be impersonated.
            $script:level = 'unknown'
            try {
                $current.RunAsClient([System.IO.Pipes.PipeStreamImpersonationWorker]{
                    $script:level = [string][System.Security.Principal.WindowsIdentity]::GetCurrent().ImpersonationLevel
                })
            } catch { $script:level = 'error ' + $_.Exception.Message }
            Note "conn$n impersonation $script:level"
            $reply = @{
                jsonrpc = '2.0'
                id      = $request.id
                error   = @{ code = -32010; message = 'AUTH_REQUIRED (fake endpoint)' }
            } | ConvertTo-Json -Compress -Depth 5
            $writer.WriteLine($reply)
        }
        $current.Dispose()
    }
    Note 'done'
}
catch {
    Note ("server-error " + $_.Exception.Message)
    exit 1
}

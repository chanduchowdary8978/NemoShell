# Last-resort stop: only used if "exit" in the command bar is unavailable.
# Ends pythonw/python processes whose command line contains run_nemoshell.py (nothing else).
Get-CimInstance Win32_Process |
  Where-Object { $_.CommandLine -like "*run_nemoshell.py*" -and $_.ProcessId -ne $PID } |
  ForEach-Object { Write-Host "Stopping PID $($_.ProcessId)"; Stop-Process -Id $_.ProcessId }

# AKF demo: akf receipts (record with: vhs demo.tape)
Output docs/images/demo.gif
Set Shell "bash"
Set FontSize 18
Set Width 1100
Set Height 620
Set Theme "Dracula"
Set TypingSpeed 40ms
Set Padding 24

Hide
Type "export PS1='$ ' && clear"
Enter
Show

Type "# AKF: the AI native file format (EXIF for AI)"
Enter
Type "# Did your coding agent's tests really pass?"
Enter
Sleep 800ms

Type "akf receipts --all"
Enter
Wait@60s /^\$$/
Sleep 5s

Hide
Type "clear"
Enter
Wait@10s /^\$$/
Show

Type "akf receipts --share"
Enter
Wait@60s /^\$$/
Sleep 5s

Type "# Works with 25 coding agents: Claude Code, Codex, Cursor, Gemini, Kimi, Qwen..."
Enter
Type "# Try AKF: pipx run akf receipts --share  ·  akf.dev"
Enter
Sleep 4s

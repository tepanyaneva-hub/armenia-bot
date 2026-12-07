@echo off
cd /d "%~dp0"
echo ===== Changes in the project =====
git status --short
echo.
echo Check the list above: the file .env must NOT be there.
echo.
set /p MSG=Short note about the changes (English letters, or just press Enter): 
if "%MSG%"=="" set MSG=Update
git add .
git commit -m "%MSG%"
git pull --rebase
git push
echo.
echo ===== Done. If there are no red errors above, the server will update itself within a minute. =====
pause

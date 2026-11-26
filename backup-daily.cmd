@echo off
cd /d "%~dp0"
python -c "import backup; print(backup.create_backup())"

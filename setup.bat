@echo off
echo Creating virtual environment...
python -m venv venv

echo Activating and installing dependencies...
call venv\Scripts\activate.bat
pip install --upgrade pip
pip install -r requirements.txt

echo.
echo Setup complete!
echo Drop your music into the "music\" folder, then run:
echo   venv\Scripts\activate
echo   python main.py
pause

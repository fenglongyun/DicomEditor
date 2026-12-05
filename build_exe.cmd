@echo off
setlocal
set "PROJECT_ROOT=%~dp0"
pushd "%PROJECT_ROOT%" || exit /b 1

if not exist ".venv\Scripts\python.exe" (
    echo Python environment not found. Create it with: python -m venv .venv
    popd
    exit /b 1
)

".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --windowed --onefile --name DicomTagEditor --collect-all pydicom "app.py"
if errorlevel 1 (
    echo PyInstaller build failed.
    popd
    exit /b 1
)

echo Executable created: "%PROJECT_ROOT%dist\DicomTagEditor.exe"
popd
endlocal

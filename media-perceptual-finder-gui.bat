@echo off
setlocal
set "ROOT=%~dp0"
python "%ROOT%media-perceptual-finder-gui.py" %*

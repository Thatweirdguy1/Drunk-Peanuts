"""Release checks against the suite's own GitHub distribution."""
import json
import re
import urllib.request
import sys
import hashlib
import tempfile
from pathlib import Path
from PySide6.QtCore import QThread, Signal, QUrl, QProcess
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox


RELEASES = 'https://github.com/Thatweirdguy1/Drunk-Peanuts/releases/latest'
API = 'https://api.github.com/repos/Thatweirdguy1/Drunk-Peanuts/releases/latest'


def newer_version(current, candidate):
    pattern = r'v?(\d+)\.(\d+)\.(\d+)'
    old, new = re.fullmatch(pattern, current), re.fullmatch(pattern, candidate)
    return bool(old and new and tuple(map(int,new.groups())) > tuple(map(int,old.groups())))


class ReleaseCheck(QThread):
    found = Signal(str)
    failed = Signal(str)

    def __init__(self, current, parent):
        super().__init__(parent)
        self.current = current

    def run(self):
        try:
            request = urllib.request.Request(API, headers={'User-Agent':'Drunk-Peanuts desktop update checker','Accept':'application/vnd.github+json'})
            with urllib.request.urlopen(request, timeout=8) as response:
                release = json.loads(response.read(1_000_000))
            tag = release.get('tag_name','')
            self.found.emit(tag if newer_version(self.current,tag) and not release.get('prerelease') else '')
        except (OSError, ValueError) as error:
            self.failed.emit(str(error))


def show_release(parent, version):
    if version and QMessageBox.question(parent,'Drunk Peanuts update',f'{version} is available. Open official downloads?') == QMessageBox.Yes:
        QDesktopServices.openUrl(QUrl(RELEASES))


class InstallerDownload(QThread):
    ready = Signal(str)
    failed = Signal(str)

    def __init__(self, version, parent):
        super().__init__(parent); self.version = version

    def run(self):
        try:
            version = self.version.removeprefix('v')
            if not re.fullmatch(r'\d+\.\d+\.\d+',version): raise ValueError('Invalid release version')
            name = f'DrunkPeanuts-{version}-Setup.exe'
            base = f'https://github.com/Thatweirdguy1/Drunk-Peanuts/releases/download/v{version}/'
            with urllib.request.urlopen(base+'SHA256SUMS.txt',timeout=15) as response:
                checksums = response.read(100_000).decode('ascii')
            expected = next((line.split()[0] for line in checksums.splitlines() if len(line.split()) == 2 and line.split()[1] == name),None)
            if not expected or not re.fullmatch(r'[0-9a-fA-F]{64}',expected): raise ValueError('Release checksum is unavailable')
            folder = Path(tempfile.mkdtemp(prefix='dp-update-')); target = folder/name
            digest = hashlib.sha256()
            try:
                with urllib.request.urlopen(base+name,timeout=30) as response, target.open('wb') as output:
                    while chunk := response.read(1024*1024):
                        if self.isInterruptionRequested(): raise OSError('Download canceled')
                        digest.update(chunk); output.write(chunk)
                if digest.hexdigest() != expected.lower(): raise ValueError('Installer checksum does not match release')
            except Exception:
                target.unlink(missing_ok=True); raise
            self.ready.emit(str(target))
        except (OSError, ValueError) as error:
            self.failed.emit(str(error))


def install_update(parent, version):
    if sys.platform != 'win32' or not getattr(sys,'frozen',False):
        show_release(parent,version); return
    if QMessageBox.question(parent,'Drunk Peanuts update',f'Download and install {version}?') != QMessageBox.Yes: return
    download = InstallerDownload(version,parent)
    parent.update_download = download
    result = []
    def finished():
        parent.update_download = None
        if result and QMessageBox.question(parent,'Update ready','The release checksum matches. Close workspaces and launch the installer?') == QMessageBox.Yes:
            if parent.close(): QProcess.startDetached(result[0],[])
    download.ready.connect(result.append)
    download.failed.connect(lambda error:QMessageBox.warning(parent,'Update download',error))
    download.finished.connect(finished)
    download.finished.connect(download.deleteLater)
    download.start()

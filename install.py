"""Build the Windows settings host and install the local Playwright dependency."""
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
DEPS = ROOT / ".deps"
VERSION = "1.0.4402.50"
SDK_URL = ("https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/"
           f"{VERSION}/microsoft.web.webview2.{VERSION}.nupkg")
SDK_SHA256 = "ce932a5fc2e49a050839434eec3d31f8ff0b7cb8e2ffcc79cb541b256f4b1f2b"


def build_host():
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    if not csc.is_file():
        raise SystemExit("需要 64 位 Windows 和 .NET Framework 4.8。")
    DEPS.mkdir(exist_ok=True)
    package = DEPS / "wv2-sdk.zip"
    if not package.exists() or sha256(package.read_bytes()).hexdigest() != SDK_SHA256:
        print("正在从 NuGet 获取 WebView2 SDK…", flush=True)
        with urlopen(SDK_URL, timeout=90) as response:
            data = response.read()
        if sha256(data).hexdigest() != SDK_SHA256:
            raise SystemExit("WebView2 SDK 校验未通过，已停止安装。")
        package.write_bytes(data)
    libraries = ["Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll"]
    with ZipFile(package) as sdk:
        for name in libraries:
            (DEPS / name).write_bytes(sdk.read("lib/net462/" + name))
        (DEPS / "WebView2Loader.dll").write_bytes(sdk.read("runtimes/win-x64/native/WebView2Loader.dll"))
        (DEPS / "LICENSE-WebView2.txt").write_bytes(sdk.read("LICENSE.txt"))
    subprocess.run([str(csc), "/nologo", "/target:winexe", "/platform:x64", "/codepage:65001",
                    "/out:.deps/SettingsWindow.exe", "/r:System.Drawing.dll", "/r:System.Windows.Forms.dll",
                    *["/r:.deps/" + lib for lib in libraries], "SettingsWindow.cs"], cwd=ROOT, check=True)


if __name__ == "__main__":
    if sys.platform != "win32" or sys.maxsize <= 2**32 or sys.version_info < (3, 10):
        raise SystemExit("需要 Windows x64 及 64 位 Python 3.10 或更高版本。")
    build_host()
    subprocess.run([sys.executable, "-m", "pip", "install", "--target", str(DEPS),
                    "--upgrade", "-r", "requirements.txt"], cwd=ROOT, check=True)
    (ROOT / "library-url.txt").touch(exist_ok=True)
    print("安装完成。请在 library-url.txt 保存自己的图书馆预约首页链接，然后双击「预约设置.cmd」。")

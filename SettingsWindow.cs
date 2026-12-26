using System;
using System.IO;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;
using System.Runtime.InteropServices;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

class SettingsWindow : Form {
    const string Home = "https://reserve.local/index.html";
    readonly WebView2 view = new WebView2 { Dock = DockStyle.Fill };
    bool dirty;

    [DllImport("user32.dll")]
    static extern bool SetProcessDpiAwarenessContext(IntPtr awareness);

    [DllImport("user32.dll")]
    static extern bool DestroyIcon(IntPtr icon);

    static Icon BookIcon() {
        using (var bitmap = new Bitmap(64, 64))
        using (var draw = Graphics.FromImage(bitmap))
        using (var outline = new GraphicsPath())
        using (var fill = new SolidBrush(Color.FromArgb(26,115,232)))
        using (var stroke = new Pen(Color.White, 4)) {
            draw.SmoothingMode = SmoothingMode.AntiAlias;
            outline.AddArc(1,1,36,36,180,90);
            outline.AddArc(27,1,36,36,270,90);
            outline.AddArc(27,27,36,36,0,90);
            outline.AddArc(1,27,36,36,90,90);
            outline.CloseFigure();
            draw.FillPath(fill,outline);
            stroke.LineJoin = LineJoin.Round;
            draw.DrawPolygon(stroke,new Point[] {
                new Point(11,17),new Point(20,16),new Point(32,20),new Point(44,16),
                new Point(53,17),new Point(53,45),new Point(44,44),new Point(32,48),
                new Point(20,44),new Point(11,45)
            });
            draw.DrawLine(stroke,32,20,32,48);
            var handle = bitmap.GetHicon();
            try { return (Icon)Icon.FromHandle(handle).Clone(); }
            finally { DestroyIcon(handle); }
        }
    }

    [STAThread]
    static void Main() {
        SetProcessDpiAwarenessContext(new IntPtr(-4));
        Application.EnableVisualStyles();
        Console.OutputEncoding = new UTF8Encoding(false);
        Console.InputEncoding = new UTF8Encoding(false);
        Application.Run(new SettingsWindow());
    }

    SettingsWindow() {
        Text = "中农图书馆 · 座位预约";
        Icon = BookIcon();
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = System.Drawing.Color.FromArgb(248,249,250);
        AutoScaleMode = AutoScaleMode.None;
        var area = Screen.PrimaryScreen.WorkingArea;
        float scale;
        using (var graphics = CreateGraphics()) scale = graphics.DpiX / 96f;
        // The OS may have created a handle while querying DPI. Center explicitly.
        Width = Math.Min((int)(1100*scale), area.Width - 32);
        Height = Math.Min((int)(866*scale), area.Height - 32);
        MinimumSize = new System.Drawing.Size((int)(390*scale), (int)(420*scale));
        CenterToScreen();
        Controls.Add(view);
        Shown += LoadUI;
        FormClosing += (sender, e) => {
            if (dirty && e.CloseReason == CloseReason.UserClosing)
                e.Cancel = MessageBox.Show(this, "还有未保存的预约设置。放弃更改并关闭窗口？",
                    Text, MessageBoxButtons.OKCancel, MessageBoxIcon.Question,
                    MessageBoxDefaultButton.Button2) != DialogResult.OK;
        };
    }

    async void LoadUI(object sender, EventArgs args) {
        try {
            var root = Directory.GetCurrentDirectory();
            var env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(root, ".settings-view"));
            await view.EnsureCoreWebView2Async(env);
            var web = view.CoreWebView2;
            web.Settings.AreDefaultContextMenusEnabled = false;
            web.Settings.AreDevToolsEnabled = false;
            web.Settings.IsStatusBarEnabled = false;
            web.Settings.IsPasswordAutosaveEnabled = false;
            web.Settings.IsGeneralAutofillEnabled = false;
            web.Settings.AreHostObjectsAllowed = false;
            web.SetVirtualHostNameToFolderMapping("reserve.local", Path.Combine(root, "ui"),
                CoreWebView2HostResourceAccessKind.Deny);
            web.NavigationStarting += (s,e) => e.Cancel = e.Uri != Home;
            web.NewWindowRequested += (s,e) => e.Handled = true;
            web.WebMessageReceived += (s,e) => {
                if (e.Source != Home) return;
                var msg = e.WebMessageAsJson;
                if (msg == "true" || msg == "false") dirty = msg == "true";
                else Console.WriteLine(msg);
            };
            web.Navigate(Home);
            while (!IsDisposed) {
                string line = await Task.Run(() => Console.ReadLine());
                if (IsDisposed) return;
                if (line == null) { Close(); return; }
                if (web.Source == Home) web.PostWebMessageAsJson(line);
            }
        } catch (Exception error) {
            if (!IsDisposed) {
                MessageBox.Show(this, "无法加载设置窗口\n" + error.Message, Text);
                Close();
            }
        }
    }
}

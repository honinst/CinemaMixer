// Per-player setup for Windows. Discovery reads metadata only. All changes run
// through the same Python installer, after the user chooses the target(s).
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;

internal static class Setup
{
    const string ZipName = "python-3.14.7-embed-amd64.zip";
    const string Hash = "d297e5ff019966817ad8502465176139f2d3d840fa4ed84b13bed399a6ab1f15";
    const string Source = "https://www.python.org/ftp/python/3.14.7/";
    static readonly string Root = Path.GetDirectoryName(typeof(Setup).Assembly.Location);
    static readonly string Data = Path.Combine(Environment.GetEnvironmentVariable("LOCALAPPDATA") ??
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "CinemaMixer");
    static readonly string Integrations = Path.Combine(Data, "integrations");
    // A verified offline kit can travel with Setup.exe. A command-line cache
    // takes precedence. Keep ordinary downloads in the user's profile.
    static string Cache = File.Exists(Path.Combine(Root, "cache", ZipName)) ?
        Path.Combine(Root, "cache") : Path.Combine(Data, "cache");
    static bool Offline;
    static readonly StringComparer IgnoreCase = StringComparer.OrdinalIgnoreCase;
    static readonly Dictionary<string,string> Names = new Dictionary<string,string>(IgnoreCase) {
        {"vlc.exe","VLC"}, {"mpc-hc64.exe","MPC-HC"}, {"mpc-be64.exe","MPC-BE"},
        {"PotPlayerMini64.exe","PotPlayer"}, {"mpv.exe","mpv"},
        {"mpvnet.exe","mpv.net"}, {"mpv.net.exe","mpv.net"}
    };
    static bool Russian
    {
        get {
            string lang = Environment.GetEnvironmentVariable("CINEMAMIXER_LANG");
            return IgnoreCase.Equals(lang, "ru");
        }
    }
    static string T(string en, string ru) { return Russian ? ru : en; }

    static void Verify(string path)
    {
        using (var sha = SHA256.Create())
        using (var file = File.OpenRead(path))
        {
            var hex = BitConverter.ToString(sha.ComputeHash(file)).Replace("-", "");
            if (!hex.Equals(Hash, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("SHA-256 mismatch: " + path);
        }
    }

    sealed class Bootstrap : IDisposable
    {
        readonly string temp = Path.Combine(Path.GetTempPath(), "CinemaMixer-" + Guid.NewGuid().ToString("N"));
        readonly string script = Path.Combine(Root, "install.py");
        string boot;
        public void Prepare()
        {
            if (!File.Exists(script))
                throw new FileNotFoundException(T("Extract the complete ZIP first.", "Сначала распакуйте архив целиком."), script);
            Directory.CreateDirectory(temp);
            string zip = Path.Combine(Cache, ZipName);
            if (!File.Exists(zip))
            {
                if (Offline) throw new FileNotFoundException(T("Missing offline file ", "Нет файла в кеше ") + zip);
                Directory.CreateDirectory(Cache);
                string download = Path.Combine(temp, ZipName);
                ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
                using (var web = new WebClient()) web.DownloadFile(Source + ZipName, download);
                Verify(download);
                File.Copy(download, zip, false);
            }
            Verify(zip);
            boot = Path.Combine(temp,"boot");
            ZipFile.ExtractToDirectory(zip, boot);
        }
        public string Invoke(string arguments)
        {
            var start = new ProcessStartInfo(Path.Combine(boot, "python.exe"),
                "-X utf8 -I -B \"" + script + "\" " + arguments);
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            start.WorkingDirectory = boot;
            start.RedirectStandardOutput = start.RedirectStandardError = true;
            start.StandardOutputEncoding = start.StandardErrorEncoding = Encoding.UTF8;
            using (var p = Process.Start(start))
            {
                var error = p.StandardError.ReadToEndAsync();
                string output = p.StandardOutput.ReadToEnd();
                p.WaitForExit();
                string result = (output + Environment.NewLine + error.Result).Trim();
                if (p.ExitCode != 0) throw new InvalidOperationException(
                    result.Length == 0 ? "install.py (" + p.ExitCode + ")" : result);
                return result;
            }
        }
        public void Dispose()
        {
            try { if (Directory.Exists(temp)) Directory.Delete(temp, true); }
            catch (Exception ex) { Console.Error.WriteLine(ex.Message); }
        }
    }

    // Never pass command lines from the registry to a shell. Restrict discovery
    // to existing local EXEs with supported names, and ignore unavailable roots.
    static string LocalPath(string input)
    {
        if (String.IsNullOrWhiteSpace(input)) return null;
        string s = input.Trim().Trim('"');
        if (s.Length < 3 || s[1] != ':' || s[2] != '\\' || !Char.IsLetter(s[0])) return null;
        var kind = new DriveInfo(s.Substring(0,3)).DriveType;
        if (kind != DriveType.Fixed && kind != DriveType.Removable && kind != DriveType.Ram) return null;
        return Path.GetFullPath(s);
    }
    static string IconPath(string value)
    {
        if (String.IsNullOrWhiteSpace(value)) return null;
        int end = value.IndexOf(".exe", StringComparison.OrdinalIgnoreCase);
        return end < 0 ? null : value.Substring(0, end + 4).Trim().Trim('"');
    }
    static string Architecture(string path)
    {
        using (var f = new BinaryReader(File.Open(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite)))
        {
            if (f.ReadUInt16() != 0x5a4d) return "";
            f.BaseStream.Position = 60;
            f.BaseStream.Position = f.ReadUInt32();
            if (f.ReadUInt32() != 0x4550) return "";
            switch (f.ReadUInt16())
            {
                case 0x8664: return "x64";
                case 0x014c: return "x86";
                default: return "";
            }
        }
    }
    static string Marker(string path)
    {
        using (var sha = SHA256.Create())
        {
            byte[] raw = Encoding.UTF8.GetBytes(path.ToLowerInvariant());
            string key = BitConverter.ToString(sha.ComputeHash(raw), 0, 10).Replace("-", "").ToLowerInvariant();
            return Path.Combine(Integrations, key, "KinoMRX", "integration.json");
        }
    }
    static Dictionary<string,object> ReadMarker(string file)
    {
        const int limit = 16*1024*1024;
        if (new FileInfo(file).Length > limit) throw new InvalidDataException(
            T("Installation record too large.", "Файл установки слишком большой."));
        var json = new JavaScriptSerializer { MaxJsonLength = limit };
        return json.Deserialize<Dictionary<string,object>>(File.ReadAllText(file));
    }
    sealed class Target
    {
        public string Exe, Name, Build, State, Details;
        public bool Enabled, Blocked;
        public Target(string path)
        {
            Exe = path;
            Name = Names[Path.GetFileName(path)];
            Inspect();
        }
        void Block(string reason) { Blocked = true; State = reason; }
        public void Inspect()
        {
            Enabled = Blocked = false;
            State = Build = Details = "";
            try
            {
                if (!File.Exists(Exe)) { Block(T("File missing","Файл не найден")); return; }
                string dir = Path.Combine(Path.GetDirectoryName(Exe), "KinoMRX");
                string marker = Marker(Exe);
                if (File.Exists(marker))
                {
                    var data = ReadMarker(marker);
                    if (!IgnoreCase.Equals(data["path"] as string, Exe) ||
                        !IgnoreCase.Equals(data["exe"] as string, Path.GetFileName(Exe)))
                    {
                        Block(T("Folder in use","Каталог занят"));
                        return;
                    }
                    Enabled = true;
                    State = T("Enabled","Подключено");
                }
                else if (File.Exists(Path.Combine(dir, "cinemamixer.json")))
                {
                    Block(T("Separate copy","Отдельная копия"));
                    Details = T("This copy already contains CinemaMixer. Select the original player to connect it.",
                        "Эта копия уже содержит CinemaMixer. Для подключения выберите исходный плеер.");
                    return;
                }
                string arch = Architecture(Exe);
                var v = FileVersionInfo.GetVersionInfo(Exe);
                if (Name == "PotPlayer" && v.FileMajorPart == 0)
                {
                    string dll = Path.Combine(Path.GetDirectoryName(Exe), "PotPlayer64.dll");
                    if (File.Exists(dll)) v = FileVersionInfo.GetVersionInfo(dll);
                }
                Build = (v.FileMajorPart > 0 ? String.Format("{0}.{1}.{2}  ",
                    v.FileMajorPart, v.FileMinorPart, v.FileBuildPart) : "") + arch;
                if (Enabled) return; // Still allow removal after a player update.
                if (arch != "x64" && !(Name == "VLC" && arch == "x86"))
                    Block(T("Needs x64", "Нужен x64"));
                else if (Name == "VLC" && (v.FileMajorPart != 3 || v.FileMinorPart != 0 || v.FileBuildPart != 24))
                    Block(T("Needs VLC 3.0.24","Нужен VLC 3.0.24"));
                else State = T("Not enabled","Не подключено");
                if (!Blocked && Name == "VLC")
                    Details = T("VLC requires write access to the player folder. Program Files may require administrator rights.",
                        "Для VLC нужна запись в папку плеера. Для Program Files могут потребоваться права администратора.");
            }
            catch (Exception ex)
            {
                if (!Enabled) Block(T("Cannot inspect","Ошибка проверки"));
                Details = ex.Message;
            }
        }
    }

    sealed class Finder
    {
        readonly Dictionary<string,Target> targets = new Dictionary<string,Target>(IgnoreCase);
        public IEnumerable<Target> Items { get { return targets.Values.OrderBy(x => x.Name).ThenBy(x => x.Exe); } }
        public bool Add(string candidate)
        {
            try
            {
                string path = LocalPath(candidate);
                if (path == null || !Names.ContainsKey(Path.GetFileName(path)) || !File.Exists(path)) return false;
                if (!targets.ContainsKey(path)) targets.Add(path, new Target(path));
                return true;
            }
            catch (Exception) { return false; }
        }
        void Folder(string raw)
        {
            try
            {
                string dir = LocalPath(raw);
                if (dir != null && Directory.Exists(dir))
                    foreach (string leaf in Names.Keys) Add(Path.Combine(dir, leaf));
            }
            catch (Exception) { }
        }
        void RegistryEntries(RegistryHive hive, RegistryView view)
        {
            const string Windows = @"SOFTWARE\Microsoft\Windows\CurrentVersion\";
            using (var root = RegistryKey.OpenBaseKey(hive, view))
            {
                foreach (string leaf in Names.Keys)
                {
                    try
                    {
                        using (var k = root.OpenSubKey(Windows + @"App Paths\" + leaf))
                            if (k != null) Add((string)k.GetValue(null));
                    }
                    catch (Exception) { }
                }
                using (var vlc = root.OpenSubKey(@"SOFTWARE\VideoLAN\VLC"))
                    if (vlc != null) Folder(vlc.GetValue("InstallDir") as string);
                using (var apps = root.OpenSubKey(Windows + "Uninstall"))
                {
                    if (apps == null) return;
                    foreach (string id in apps.GetSubKeyNames())
                    {
                        try
                        {
                            using (var k = apps.OpenSubKey(id))
                            {
                                if (k == null) continue;
                                string title = (id + " " + k.GetValue("DisplayName")).ToLowerInvariant();
                                if (!new[]{"vlc","mpv","mpc-hc","mpc-be","media player classic","potplayer"}.Any(title.Contains))
                                    continue;
                                Folder(k.GetValue("InstallLocation") as string);
                                var icon = IconPath(k.GetValue("DisplayIcon") as string);
                                if (icon != null) { Add(icon); Folder(Path.GetDirectoryName(icon)); }
                                var uninstaller = IconPath(k.GetValue("UninstallString") as string);
                                if (uninstaller != null) Folder(Path.GetDirectoryName(uninstaller));
                            }
                        }
                        catch (Exception) { }
                    }
                }
            }
        }
        public void Discover()
        {
            try
            {
                foreach (string dir in Directory.EnumerateDirectories(Integrations))
                {
                    try
                    {
                        string file = Path.Combine(dir, "KinoMRX", "integration.json");
                        if (!File.Exists(file)) continue;
                        string path = LocalPath(ReadMarker(file)["path"] as string);
                        if (path != null && IgnoreCase.Equals(file, Marker(path))) Add(path);
                    }
                    catch (Exception) { }
                }
            }
            catch (Exception) { }
            foreach (var hive in new[]{RegistryHive.CurrentUser,RegistryHive.LocalMachine})
            foreach (var view in new[]{RegistryView.Registry64,RegistryView.Registry32})
            {
                try { RegistryEntries(hive, view); } catch (Exception) { }
            }
            string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            foreach (string root in new[]{Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), Path.Combine(local,"Programs"),local})
            {
                if (String.IsNullOrEmpty(root)) continue;
                foreach (string name in new[]{@"VideoLAN\VLC","VLC","MPC-HC","MPC-HC x64","MPC-BE","MPC-BE x64",
                        @"K-Lite Codec Pack\MPC-HC64", @"DAUM\PotPlayer","PotPlayer","mpv","mpv.net","mpvnet"})
                    Folder(Path.Combine(root, name));
            }
        }
    }

    static string Arguments(string path, bool enable)
    {
        // File names cannot contain quotes. Duplicate trailing directory
        // separators in the cache argument so Windows preserves a drive root.
        if (!enable) return "--disable \"" + path + "\"";
        string dir = Cache.TrimEnd('\\') + new string('\\', 2 * (Cache.Length - Cache.TrimEnd('\\').Length));
        return "--enable \"" + path + "\" --cache \"" + dir + "\"" + (Offline ? " --offline" : "");
    }

    sealed class Manager : Form
    {
        static readonly Color Ink = Color.FromArgb(30,45,65);
        static readonly Color Muted = Color.FromArgb(72,90,111);
        static readonly Color Accent = Color.FromArgb(24,91,190);
        static readonly Color Success = Color.FromArgb(0,112,79);
        static readonly Color Error = Color.FromArgb(163,56,29);
        readonly Finder finder = new Finder();
        readonly ListView list = new ListView();
        readonly Button browse, all, clear, enable, disable;
        readonly ProgressBar progress = new ProgressBar();
        readonly Label status = new Label();
        readonly TextBox detail = new TextBox();
        bool busy, updating;

        static Label Line(string text, Color color, int size)
        {
            return new Label { Text = text, Font = new Font("Segoe UI",size,
                size > 12 ? FontStyle.Bold : FontStyle.Regular), ForeColor = color,
                AutoEllipsis = true, Dock = DockStyle.Fill, Margin = Padding.Empty,
                TextAlign = ContentAlignment.MiddleLeft, UseMnemonic = false };
        }
        static FlowLayoutPanel Buttons(FlowDirection direction)
        {
            return new FlowLayoutPanel { FlowDirection = direction, Dock = DockStyle.Fill,
                WrapContents = false, Margin = Padding.Empty };
        }
        Button ActionButton(string text, EventHandler click, bool primary)
        {
            var b = new Button { Text = text, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
                FlatStyle = FlatStyle.Flat, BackColor = primary ? Accent : Color.White,
                ForeColor = primary ? Color.White : Ink, Margin = new Padding(0, 4, 8, 4),
                Padding = new Padding(12, 3, 12, 3), MinimumSize = new Size(0,35) };
            b.FlatAppearance.BorderColor = primary ? Accent : Color.FromArgb(193,203,217);
            if (primary) b.EnabledChanged += delegate {
                b.BackColor = b.Enabled ? Accent : Color.FromArgb(236,240,246);
                b.FlatAppearance.BorderColor = b.Enabled ? Accent : Color.FromArgb(193,203,217);
            };
            b.Click += click;
            return b;
        }

        public Manager()
        {
            SuspendLayout();
            Text = "CinemaMixer  ·  " + T("Player integration","Подключение плееров");
            BackColor = Color.White;
            Font = new Font("Segoe UI", 10);
            ForeColor = Ink;
            AutoScaleMode = AutoScaleMode.Dpi;
            AutoScaleDimensions = new SizeF(96,96);
            StartPosition = FormStartPosition.CenterScreen;
            ClientSize = new Size(940,600);
            MinimumSize = new Size(820,532);
            Padding = new Padding(24,16,24,16);
            var grid = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1,
                RowCount = 10, Margin = Padding.Empty };
            grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));
            foreach (int size in new[]{42,36,49,0,74,34,6,36,46,4})
                grid.RowStyles.Add(size == 0 ? new RowStyle(SizeType.Percent,100) :
                    new RowStyle(SizeType.Absolute, size));
            Controls.Add(grid);
            grid.Controls.Add(Line("CinemaMixer", Ink, 22),0,0);
            grid.Controls.Add(Line(T("Close your players. Select the ones that should start CinemaMixer automatically.",
                "Закройте плееры. Отметьте те, в которых CinemaMixer должен включаться автоматически."), Muted, 11),0,1);
            var toolbar = Buttons(FlowDirection.LeftToRight);
            browse = ActionButton(T("Add player…","Добавить плеер…"), Browse, false);
            all = ActionButton(T("Select all","Выбрать все"), delegate { SelectRows(true); }, false);
            clear = ActionButton(T("Clear selection","Снять выбор"), delegate { SelectRows(false); }, false);
            toolbar.Controls.AddRange(new Control[]{browse,all,clear});
            grid.Controls.Add(toolbar,0,2);
            list.View = View.Details;
            list.FullRowSelect = list.CheckBoxes = list.ShowItemToolTips = true;
            list.MultiSelect = list.HideSelection = false;
            list.HeaderStyle = ColumnHeaderStyle.Nonclickable;
            list.BorderStyle = BorderStyle.FixedSingle;
            list.Dock = DockStyle.Fill;
            list.Margin = new Padding(0,4,0,7);
            list.Columns.Add(T("Player","Плеер"), 132);
            list.Columns.Add(T("Version","Версия"), 155);
            list.Columns.Add(T("CinemaMixer","Подключение"), 180);
            list.Columns.Add(T("Executable","Файл плеера"), 360);
            list.Resize += delegate {
                int remaining = list.ClientSize.Width - SystemInformation.VerticalScrollBarWidth - 6;
                for (int i=0; i<3; ++i) remaining -= list.Columns[i].Width;
                list.Columns[3].Width = Math.Max(200,remaining);
            };
            list.ItemCheck += delegate(object sender, ItemCheckEventArgs e) {
                if (!updating && (busy || ((Target)list.Items[e.Index].Tag).Blocked))
                    e.NewValue = e.CurrentValue;
            };
            list.ItemChecked += delegate { if (!updating && !busy) UpdateActions(); };
            list.SelectedIndexChanged += delegate { if (!updating) ShowDetails(); };
            grid.Controls.Add(list,0,3);
            detail.Dock = DockStyle.Fill;
            detail.ReadOnly = detail.Multiline = true;
            detail.BorderStyle = BorderStyle.None;
            detail.BackColor = Color.FromArgb(244,247,251);
            detail.ForeColor = Ink;
            detail.ScrollBars = ScrollBars.Vertical;
            detail.Margin = Padding.Empty;
            detail.TabStop = false;
            grid.Controls.Add(detail,0,4);
            grid.Controls.Add(Line(T("During playback, press Ctrl+Alt+M or use the CinemaMixer icon by the clock.",
                "Во время просмотра нажмите Ctrl+Alt+M или значок CinemaMixer у часов."),Muted,10),0,5);
            progress.Dock = DockStyle.Fill;
            progress.Margin = Padding.Empty;
            progress.Visible = false;
            grid.Controls.Add(progress,0,6);
            status.Dock = DockStyle.Fill;
            status.AutoEllipsis = true;
            status.TextAlign = ContentAlignment.MiddleLeft;
            status.UseMnemonic = false;
            status.Margin = Padding.Empty;
            grid.Controls.Add(status,0,7);
            var actions = Buttons(FlowDirection.RightToLeft);
            enable = ActionButton(T("Enable in selected","Подключить в выбранных"), delegate { Apply(true); }, true);
            disable = ActionButton(T("Disable in selected","Отключить в выбранных"), delegate { Apply(false); }, false);
            actions.Controls.AddRange(new Control[]{enable, disable});
            grid.Controls.Add(actions,0,8);
            FormClosing += delegate(object sender, FormClosingEventArgs e) {
                if (busy && e.CloseReason == CloseReason.UserClosing) e.Cancel = true;
            };
            UpdateActions();
            ResumeLayout(true);
        }

        IEnumerable<ListViewItem> Rows(bool toEnable)
        {
            return list.Items.Cast<ListViewItem>().Where(row => {
                var t = (Target)row.Tag;
                return row.Checked && !t.Blocked && t.Enabled != toEnable;
            });
        }
        void UpdateActions()
        {
            browse.Enabled = !busy;
            all.Enabled = !busy && list.Items.Cast<ListViewItem>().Any(row => !((Target)row.Tag).Blocked && !row.Checked);
            int off = Rows(false).Count(), on = Rows(true).Count();
            clear.Enabled = !busy && (off + on) > 0;
            enable.Enabled = !busy && on > 0;
            disable.Enabled = !busy && off > 0;
            status.ForeColor = Muted;
            if (on + off > 0)
                status.Text = String.Format(T("{0} selected    ·    {1} to enable    ·    {2} to disable",
                    "Выбрано {0}    ·    Можно подключить {1}    ·    Можно отключить {2}"), on+off, on, off);
            else if (list.Items.Count == 0)
                status.Text = T("No players detected. Add the player’s EXE to continue.",
                    "Плееры не найдены. Выберите «Добавить плеер» и укажите файл EXE.");
            else status.Text = T("Select players using the checkboxes. Changes apply only after clicking a button below.",
                "Отметьте плееры галочками и выберите действие внизу окна.");
        }
        void SelectRows(bool value)
        {
            updating = true;
            foreach (ListViewItem row in list.Items) if (!((Target)row.Tag).Blocked) row.Checked = value;
            updating = false;
            UpdateActions();
        }
        void ShowDetails()
        {
            if (list.SelectedItems.Count > 0)
            {
                var t = (Target)list.SelectedItems[0].Tag;
                detail.Text = t.Exe + Environment.NewLine + (String.IsNullOrEmpty(t.Details) ? t.State : t.Details);
            }
            else detail.Text = T(
                "VLC 3.0.24 (x86/x64) needs write access to its folder. MPC-HC, MPC-BE, PotPlayer, mpv and mpv.net require x64.\r\nAdd portable players manually. Keep this setup folder to disable the integration later.",
                "VLC 3.0.24 (x86/x64) требует записи в свою папку. MPC-HC, MPC-BE, PotPlayer, mpv и mpv.net поддерживаются в версии x64.\r\nПереносные версии можно добавить вручную. Сохраните установщик для отключения микшера.");
        }
        void PaintRow(ListViewItem item, bool error)
        {
            var t = (Target)item.Tag;
            item.ToolTipText = t.Exe;
            item.SubItems[1].Text = t.Build;
            item.SubItems[2].Text = error ? T("Failed · see below","Ошибка · см. ниже") : t.State;
            item.UseItemStyleForSubItems = false;
            item.ForeColor = t.Blocked ? Muted : Ink;
            item.SubItems[2].ForeColor = error || t.Blocked ? Error : t.Enabled ? Success : Muted;
        }
        ListViewItem AddRow(Target t)
        {
            var row = new ListViewItem(new[]{t.Name,"","",t.Exe}) { Tag=t };
            PaintRow(row,false);
            list.Items.Add(row);
            return row;
        }
        void AddFound()
        {
            var present = new HashSet<string>(list.Items.Cast<ListViewItem>().Select(x => ((Target)x.Tag).Exe),IgnoreCase);
            foreach (Target t in finder.Items) if (!present.Contains(t.Exe)) AddRow(t);
            UpdateActions();
            ShowDetails();
        }
        void Browse(object sender, EventArgs e)
        {
            using (var picker = new OpenFileDialog())
            {
                picker.Title = T("Add player executables","Выберите файлы плееров");
                picker.Filter = T("Supported players","Поддерживаемые плееры") + "|" +
                    String.Join(";",Names.Keys) + "|EXE|*.exe";
                picker.Multiselect = picker.RestoreDirectory = picker.CheckFileExists = true;
                if (picker.ShowDialog(this) != DialogResult.OK) return;
                int skipped = 0;
                foreach (string path in picker.FileNames) if (!finder.Add(path)) skipped++;
                AddFound();
                if (skipped > 0)
                {
                    status.ForeColor = Error;
                    status.Text = T("Select a supported local player EXE. Shortcuts and archives cannot be added.",
                        "Укажите локальный EXE поддерживаемого плеера. Ярлыки и архивы не подходят.");
                }
            }
        }

        void SetBusy(bool value)
        {
            busy = value;
            UpdateActions();
            progress.Visible = value;
            progress.Style = ProgressBarStyle.Marquee;
            UseWaitCursor = value;
        }
        public void Scan()
        {
            SetBusy(true);
            status.Text = T("Looking for players…","Ищу установленные плееры…");
            var job = new BackgroundWorker();
            job.DoWork += delegate { finder.Discover(); };
            job.RunWorkerCompleted += delegate(object sender, RunWorkerCompletedEventArgs e) {
                SetBusy(false);
                AddFound();
                if (e.Error != null) detail.Text = e.Error.Message;
                job.Dispose();
            };
            job.RunWorkerAsync();
        }

        static string ErrorText(Exception ex)
        {
            string s = ex.Message;
            if (ex is UnauthorizedAccessException || s.Contains("WinError 5") ||
                s.Contains("Permission denied") || s.Contains("Errno 13"))
                return T("Close the player. Check write access to its folder. Protected folders may need an administrator.",
                    "Закройте плеер и проверьте доступ к его папке. Для защищённых папок могут потребоваться права администратора.")
                    + Environment.NewLine + s;
            return s;
        }

        void Apply(bool connect)
        {
            if (busy) return;
            var rows = Rows(connect).ToArray();
            if (rows.Length == 0) return;
            var work = rows.Select(x => (Target)x.Tag).ToArray();
            SetBusy(true);
            status.Text = Offline ? T("Checking the local cache…","Проверяю локальный кеш…") :
                T("Preparing the installer. Missing components will download automatically…",
                    "Подготовка к установке. Недостающие компоненты загрузятся автоматически…");
            var job = new BackgroundWorker();
            var errors = new string[rows.Length];
            job.DoWork += delegate {
                using (var boot = new Bootstrap())
                {
                    boot.Prepare();
                    for (int i = 0; i < work.Length; i++)
                    {
                        Target t = work[i];
                        Invoke((MethodInvoker)delegate {
                            rows[i].Selected = true;
                            rows[i].EnsureVisible();
                            status.Text = String.Format("{0} / {1}    ·    {2}    ·    {3}",
                                i+1, rows.Length, t.Name, connect ? T("Enabling…","Подключаю…") : T("Disabling…","Отключаю…"));
                        });
                        try { boot.Invoke(Arguments(t.Exe, connect)); }
                        catch (Exception ex) { errors[i] = ErrorText(ex); }
                        Invoke((MethodInvoker)delegate {
                            t.Inspect();
                            if (errors[i] == null && (t.Enabled != connect || t.Blocked))
                                errors[i] = T("Could not confirm the change. Check the player folder.",
                                    "Не удалось подтвердить изменение. Проверьте папку плеера.");
                            if (errors[i] != null) t.Details = errors[i];
                            else
                            {
                                updating = true;
                                rows[i].Checked = false;
                                updating = false;
                            }
                            PaintRow(rows[i], errors[i] != null);
                            ShowDetails();
                        });
                    }
                }
            };
            job.RunWorkerCompleted += delegate(object sender, RunWorkerCompletedEventArgs e) {
                SetBusy(false);
                int failed = errors.Count(msg => msg != null);
                status.ForeColor = e.Error != null || failed > 0 ? Error : Success;
                if (e.Error != null)
                {
                    status.Text = T("Setup could not start. See details above.","Не удалось запустить установку. Подробности выше.");
                    detail.Text = ErrorText(e.Error);
                }
                else if (failed > 0)
                {
                    var row = rows[Array.FindIndex(errors, msg => msg != null)];
                    row.Selected = true;
                    row.EnsureVisible();
                    ShowDetails();
                    status.Text = String.Format(T("{0} completed    ·    {1} failed. Select a row to view details.",
                        "Готово {0}    ·    Ошибок {1}. Выберите строку для просмотра причины."), rows.Length-failed, failed);
                }
                else status.Text = connect ?
                    T("Done. Start your player as usual. You can close this window.",
                        "Готово. Запускайте плеер как обычно. Это окно можно закрыть.") :
                    T("CinemaMixer disabled for the selected players.","CinemaMixer отключён в выбранных плеерах.");
                job.Dispose();
            };
            job.RunWorkerAsync();
        }

        public void Test()
        {
            // Synthetic rows only. Do not query the registry or run the installer.
            var handle = list.Handle;
            var a = AddRow(new Target(@"?:\A\mpv.exe") { Blocked=false, Enabled=false, State="off" });
            var b = AddRow(new Target(@"?:\B\mpc-hc64.exe") { Blocked=false, Enabled=true, State="on" });
            var c = AddRow(new Target(@"?:\C\vlc.exe") { Blocked=true, Enabled=false, State="blocked" });
            UpdateActions();
            Require(!enable.Enabled && !disable.Enabled && all.Enabled, "opt-in");
            SelectRows(true);
            Require(a.Checked && b.Checked && !c.Checked && enable.Enabled && disable.Enabled, "select all");
            Require(Rows(true).Single() == a && Rows(false).Single() == b, "separate targets");
            SelectRows(false);
            c.Checked = true;
            Require(!c.Checked && !clear.Enabled, "blocked row");
            a.Checked = true;
            Require(enable.Enabled && !disable.Enabled && !b.Checked, "one selected");
            SetBusy(true);
            Require(!browse.Enabled && !enable.Enabled && !disable.Enabled, "busy");
            SetBusy(false);
            Require(enable.Enabled && browse.Enabled, "completed");
            Require(IconPath("\"C:\\Program Files\\VLC\\vlc.exe\",0") == @"C:\Program Files\VLC\vlc.exe", "icon path");
            Require(LocalPath(@"\\server\share\mpv.exe") == null, "nonlocal");
            Require(Marker(@"C:\Player\mpv.exe") == Marker(@"c:\player\MPV.EXE"), "case insensitive");
            Require(Marker(@"C:\Плеер\MPV.EXE").Contains(@"\555f3ebda6b7726468a7\KinoMRX\"), "UTF-8 marker");
            Require(Arguments(@"C:\Тест A\mpv.exe",false) == "--disable \"C:\\Тест A\\mpv.exe\"", "argument");
        }
        static void Require(bool success, string name)
        {
            if (!success) throw new InvalidOperationException("UI test failed: " + name);
        }
    }

    [STAThread]
    static int Main(string[] args)
    {
        bool check = (args.Length == 1 || args.Length == 2) && args[0] == "--check";
        bool list = args.Length > 0 && args[0] == "--list";
        bool test = args.Length == 1 && args[0] == "--test-ui";
        try
        {
            if ((check || list || test) && Console.IsOutputRedirected)
                Console.SetOut(new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)) { AutoFlush=true });
            if (!Environment.Is64BitOperatingSystem) throw new PlatformNotSupportedException("Windows x64 required.");
            if (check)
            {
                if (args.Length == 2) Cache = Path.GetFullPath(args[1]);
                using (var boot = new Bootstrap())
                {
                    boot.Prepare();
                    Console.WriteLine(boot.Invoke("--help"));
                }
                return 0;
            }
            if (list)
            {
                var finder = new Finder();
                if (args.Length == 1) finder.Discover();
                else foreach (string input in args.Skip(1)) finder.Add(input);
                foreach (var t in finder.Items)
                    Console.WriteLine("{0}\t{1}\t{2}\t{3}", t.Name,t.Build,t.State,t.Exe);
                return 0;
            }
            if (!test)
            {
                for (int i=0; i<args.Length; i++)
                {
                    if (args[i] == "--cache" && i+1 < args.Length) Cache = Path.GetFullPath(args[++i]);
                    else if (args[i] == "--offline") Offline = true;
                    else
                    {
                        Console.Error.WriteLine("Setup.exe [--cache DIR] [--offline] | --check [DIR] | --list [EXE ...] | --test-ui");
                        return 2;
                    }
                }
            }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (var form = new Manager())
            {
                if (test)
                {
                    form.Test();
                    Console.WriteLine("PASS setup UI, opt-in, selection, per-player actions and blocked rows");
                }
                else
                {
                    form.Shown += delegate { form.Scan(); };
                    Application.Run(form);
                }
            }
            return 0;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine(ex.ToString());
            if (!check && !test && !list)
                MessageBox.Show(ex.Message, "CinemaMixer", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;

namespace ShortsStudioDesktop
{
    internal static class NativeJobObject
    {
        private const int JobObjectExtendedLimitInformation = 9;
        private const uint JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000;

        [StructLayout(LayoutKind.Sequential)]
        private struct IO_COUNTERS
        {
            public ulong ReadOperationCount;
            public ulong WriteOperationCount;
            public ulong OtherOperationCount;
            public ulong ReadTransferCount;
            public ulong WriteTransferCount;
            public ulong OtherTransferCount;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct JOBOBJECT_BASIC_LIMIT_INFORMATION
        {
            public long PerProcessUserTimeLimit;
            public long PerJobUserTimeLimit;
            public uint LimitFlags;
            public UIntPtr MinimumWorkingSetSize;
            public UIntPtr MaximumWorkingSetSize;
            public uint ActiveProcessLimit;
            public UIntPtr Affinity;
            public uint PriorityClass;
            public uint SchedulingClass;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        {
            public JOBOBJECT_BASIC_LIMIT_INFORMATION BasicLimitInformation;
            public IO_COUNTERS IoInfo;
            public UIntPtr ProcessMemoryLimit;
            public UIntPtr JobMemoryLimit;
            public UIntPtr PeakProcessMemoryUsed;
            public UIntPtr PeakJobMemoryUsed;
        }

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern IntPtr CreateJobObject(IntPtr lpJobAttributes, string lpName);

        [DllImport("kernel32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool SetInformationJobObject(
            IntPtr hJob,
            int jobObjectInfoClass,
            IntPtr lpJobObjectInfo,
            uint cbJobObjectInfoLength
        );

        [DllImport("kernel32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool AssignProcessToJobObject(IntPtr hJob, IntPtr hProcess);

        [DllImport("kernel32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        public static extern bool CloseHandle(IntPtr hObject);

        public static IntPtr CreateKillOnCloseJob()
        {
            IntPtr job = CreateJobObject(IntPtr.Zero, null);
            if (job == IntPtr.Zero)
            {
                throw new InvalidOperationException("CreateJobObject failed: " + Marshal.GetLastWin32Error());
            }

            var info = new JOBOBJECT_EXTENDED_LIMIT_INFORMATION();
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            int size = Marshal.SizeOf(typeof(JOBOBJECT_EXTENDED_LIMIT_INFORMATION));
            IntPtr ptr = Marshal.AllocHGlobal(size);
            try
            {
                Marshal.StructureToPtr(info, ptr, false);
                if (!SetInformationJobObject(job, JobObjectExtendedLimitInformation, ptr, (uint)size))
                {
                    throw new InvalidOperationException("SetInformationJobObject failed: " + Marshal.GetLastWin32Error());
                }
            }
            finally
            {
                Marshal.FreeHGlobal(ptr);
            }
            return job;
        }

        public static bool Assign(IntPtr job, Process process)
        {
            if (job == IntPtr.Zero || process == null)
            {
                return false;
            }
            return AssignProcessToJobObject(job, process.Handle);
        }
    }

    internal static class Program
    {
        private static readonly UTF8Encoding Utf8NoBom = new UTF8Encoding(false);

        private static string GenerateToken()
        {
            byte[] buf = new byte[24];
            using (var rng = new RNGCryptoServiceProvider())
            {
                rng.GetBytes(buf);
            }
            var sb = new StringBuilder(buf.Length * 2);
            foreach (byte b in buf)
            {
                sb.Append(b.ToString("x2"));
            }
            return sb.ToString();
        }

        private static string QuoteArg(string arg)
        {
            if (string.IsNullOrEmpty(arg))
            {
                return "\"\"";
            }
            if (arg.IndexOfAny(new[] { ' ', '\t', '"' }) < 0)
            {
                return arg;
            }
            return "\"" + arg.Replace("\"", "\\\"") + "\"";
        }

        private static string FindEdgeExe()
        {
            string[] candidates = new[]
            {
                @"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                @"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"Microsoft\Edge\Application\msedge.exe"),
            };
            foreach (string path in candidates)
            {
                if (!string.IsNullOrEmpty(path) && File.Exists(path))
                {
                    return path;
                }
            }

            try
            {
                using (RegistryKey key = Registry.LocalMachine.OpenSubKey(@"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"))
                {
                    if (key != null)
                    {
                        object val = key.GetValue(null);
                        if (val != null)
                        {
                            string regPath = val.ToString();
                            if (File.Exists(regPath))
                            {
                                return regPath;
                            }
                        }
                    }
                }
            }
            catch
            {
            }

            return null;
        }

        private static Dictionary<string, object> QueryHealth(int port, string token, out int statusCode)
        {
            statusCode = 0;
            try
            {
                var req = (HttpWebRequest)WebRequest.Create(string.Format("http://127.0.0.1:{0}/api/health", port));
                req.Method = "GET";
                req.Timeout = 1500;
                req.Proxy = null;
                req.Headers["X-Studio-Token"] = token;
                using (var resp = (HttpWebResponse)req.GetResponse())
                {
                    statusCode = (int)resp.StatusCode;
                    using (var stream = resp.GetResponseStream())
                    {
                        if (stream != null)
                        {
                            using (var reader = new StreamReader(stream, Utf8NoBom))
                            {
                                string body = reader.ReadToEnd();
                                if (!string.IsNullOrEmpty(body))
                                {
                                    var serializer = new JavaScriptSerializer();
                                    return serializer.Deserialize<Dictionary<string, object>>(body);
                                }
                            }
                        }
                    }
                }
            }
            catch
            {
            }
            return null;
        }

        private static int PollHealthReady(int port, string token, int timeoutMs, Process sidecar)
        {
            DateTime deadline = DateTime.UtcNow.AddMilliseconds(timeoutMs);
            while (DateTime.UtcNow < deadline)
            {
                if (sidecar != null && sidecar.HasExited)
                {
                    return 0;
                }
                int code;
                QueryHealth(port, token, out code);
                if (code == 200)
                {
                    return 200;
                }
                Thread.Sleep(60);
            }
            return 0;
        }

        private static int ReadActiveClientCount(Dictionary<string, object> healthObj)
        {
            if (healthObj == null)
            {
                return 0;
            }
            string[] keys = new[] { "sse_clients", "active_sse_clients", "active_clients", "clients" };
            foreach (string key in keys)
            {
                object val;
                if (healthObj.TryGetValue(key, out val) && val != null)
                {
                    try
                    {
                        return Convert.ToInt32(val);
                    }
                    catch
                    {
                    }
                }
            }
            return 0;
        }

        private static void WaitForUiSessionEnd(int port, string token, Process sidecar, bool edgeExitedEarly)
        {
            // Give the browser/WebView up to 10s to open SSE if Edge delegated to another process and returned immediately.
            DateTime graceDeadline = DateTime.UtcNow.AddSeconds(edgeExitedEarly ? 10 : 2);
            bool everSawClient = false;
            int zeroStreak = 0;

            while (!sidecar.HasExited)
            {
                int code;
                var health = QueryHealth(port, token, out code);
                if (code != 200)
                {
                    break;
                }

                int clients = ReadActiveClientCount(health);
                if (clients > 0)
                {
                    everSawClient = true;
                    zeroStreak = 0;
                }
                else
                {
                    if (everSawClient)
                    {
                        zeroStreak++;
                        if (zeroStreak >= 3)
                        {
                            break;
                        }
                    }
                    else if (DateTime.UtcNow >= graceDeadline)
                    {
                        break;
                    }
                }

                Thread.Sleep(1500);
            }
        }

        private static void RequestShutdown(int port, string token)
        {
            try
            {
                var req = (HttpWebRequest)WebRequest.Create(string.Format("http://127.0.0.1:{0}/api/shutdown", port));
                req.Method = "POST";
                req.Timeout = 2000;
                req.Proxy = null;
                req.Headers["X-Studio-Token"] = token;
                req.ContentType = "application/json";
                byte[] empty = Utf8NoBom.GetBytes("{}");
                req.ContentLength = empty.Length;
                using (var s = req.GetRequestStream())
                {
                    s.Write(empty, 0, empty.Length);
                }
                using (var resp = (HttpWebResponse)req.GetResponse())
                {
                }
            }
            catch
            {
            }
        }

        private static string ResolveUiDir(string baseDir, string explicitUiDir)
        {
            if (!string.IsNullOrEmpty(explicitUiDir))
            {
                return explicitUiDir;
            }
            string[] candidates = new[]
            {
                Path.Combine(baseDir, "ui"),
                Path.Combine(baseDir, @"ui\dist"),
                Path.GetFullPath(Path.Combine(baseDir, @"..\..\ui\dist")),
            };
            foreach (string dir in candidates)
            {
                if (File.Exists(Path.Combine(dir, "index.html")))
                {
                    return dir;
                }
            }
            return Path.Combine(baseDir, "ui");
        }

        private static void ShowFatalError(bool silent, string message)
        {
            if (!silent)
            {
                MessageBox.Show(message, "Shorts Studio 啟動失敗", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        [STAThread]
        public static int Main(string[] args)
        {
            WebRequest.DefaultWebProxy = null;

            bool smokeNoBrowser = false;
            int autoCloseMs = 0;
            string explicitEngine = "";
            string enginePrefixArgs = "";
            string explicitUiDir = "";
            string explicitDataDir = "";
            string resultFile = "";

            for (int i = 0; i < args.Length; i++)
            {
                string a = args[i];
                if (a == "--smoke-no-browser") smokeNoBrowser = true;
                else if (a == "--auto-close-ms" && i + 1 < args.Length) autoCloseMs = int.Parse(args[++i]);
                else if (a == "--engine" && i + 1 < args.Length) explicitEngine = args[++i];
                else if (a == "--engine-args" && i + 1 < args.Length) enginePrefixArgs = args[++i];
                else if (a == "--ui-dir" && i + 1 < args.Length) explicitUiDir = args[++i];
                else if (a == "--data-dir" && i + 1 < args.Length) explicitDataDir = args[++i];
                else if (a == "--result-file" && i + 1 < args.Length) resultFile = args[++i];
            }

            string baseDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            string engineExe = !string.IsNullOrEmpty(explicitEngine)
                ? explicitEngine
                : Path.Combine(baseDir, @"engine\shorts-studio-engine.exe");

            if (!File.Exists(engineExe))
            {
                ShowFatalError(
                    smokeNoBrowser,
                    string.Format("找不到引擎執行檔：\n{0}\n\n請確認綠色版資料夾完整（應包含 engine\\shorts-studio-engine.exe）。", engineExe)
                );
                return 2;
            }

            string uiDir = ResolveUiDir(baseDir, explicitUiDir);
            string dataDir = !string.IsNullOrEmpty(explicitDataDir)
                ? explicitDataDir
                : Path.Combine(baseDir, "data");
            Directory.CreateDirectory(dataDir);

            string token = GenerateToken();
            IntPtr job = NativeJobObject.CreateKillOnCloseJob();
            Process sidecar = null;
            Process edgeProc = null;
            var serializer = new JavaScriptSerializer();

            try
            {
                var sidecarArgs = new StringBuilder();
                if (!string.IsNullOrEmpty(enginePrefixArgs))
                {
                    sidecarArgs.Append(enginePrefixArgs).Append(" ");
                }
                sidecarArgs
                    .Append("serve --host 127.0.0.1 --port 0 --token ")
                    .Append(QuoteArg(token))
                    .Append(" --ui-dir ")
                    .Append(QuoteArg(uiDir))
                    .Append(" --data-dir ")
                    .Append(QuoteArg(dataDir));

                var psi = new ProcessStartInfo
                {
                    FileName = engineExe,
                    Arguments = sidecarArgs.ToString(),
                    WorkingDirectory = baseDir,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                    StandardOutputEncoding = Utf8NoBom,
                    StandardErrorEncoding = Utf8NoBom,
                };
                psi.EnvironmentVariables["SHORTS_STUDIO_PORTABLE"] = "1";
                psi.EnvironmentVariables["SHORTS_STUDIO_DATA_DIR"] = dataDir;

                sidecar = Process.Start(psi);
                if (sidecar == null)
                {
                    ShowFatalError(smokeNoBrowser, "無法啟動背景引擎程序。");
                    return 3;
                }

                bool jobAssigned = NativeJobObject.Assign(job, sidecar);

                string readyLine = null;
                for (int attempt = 0; attempt < 20; attempt++)
                {
                    string line = sidecar.StandardOutput.ReadLine();
                    if (line == null)
                    {
                        break;
                    }
                    string trimmed = line.Trim();
                    if (trimmed.StartsWith("{") && trimmed.Contains("\"ready\""))
                    {
                        readyLine = trimmed;
                        break;
                    }
                }

                if (string.IsNullOrEmpty(readyLine))
                {
                    string errText = "";
                    try { errText = sidecar.StandardError.ReadToEnd(); } catch { }
                    ShowFatalError(smokeNoBrowser, "引擎未回傳啟動就緒訊號。\n" + errText);
                    return 4;
                }

                var readyObj = serializer.Deserialize<Dictionary<string, object>>(readyLine);
                int port = Convert.ToInt32(readyObj["port"]);
                int sidecarPid = Convert.ToInt32(readyObj["pid"]);

                int healthStatus = PollHealthReady(port, token, 15000, sidecar);
                if (healthStatus != 200)
                {
                    ShowFatalError(smokeNoBrowser, "引擎本機服務健康檢查逾時（/api/health 未回應 200）。");
                    return 5;
                }

                bool edgeLaunched = false;
                string appUrl = string.Format("http://127.0.0.1:{0}/?token={1}", port, token);

                if (!smokeNoBrowser)
                {
                    string edgeExe = FindEdgeExe();
                    if (!string.IsNullOrEmpty(edgeExe))
                    {
                        string userDataDir = Path.Combine(dataDir, "webview_profile");
                        Directory.CreateDirectory(userDataDir);
                        string edgeArgs = string.Format(
                            "--app={0} --user-data-dir={1} --no-first-run --no-default-browser-check --new-window --window-size=1360,880",
                            QuoteArg(appUrl),
                            QuoteArg(userDataDir)
                        );
                        var edgePsi = new ProcessStartInfo
                        {
                            FileName = edgeExe,
                            Arguments = edgeArgs,
                            UseShellExecute = false,
                        };
                        DateTime launchedAt = DateTime.UtcNow;
                        edgeProc = Process.Start(edgePsi);
                        edgeLaunched = edgeProc != null;
                        if (edgeProc != null)
                        {
                            NativeJobObject.Assign(job, edgeProc);
                            if (autoCloseMs > 0)
                            {
                                Thread.Sleep(autoCloseMs);
                            }
                            else
                            {
                                edgeProc.WaitForExit();
                                double elapsedSec = (DateTime.UtcNow - launchedAt).TotalSeconds;
                                WaitForUiSessionEnd(port, token, sidecar, elapsedSec < 8.0);
                            }
                        }
                    }
                    else
                    {
                        // Fallback: open in default browser and keep sidecar alive while SSE clients remain active.
                        Process.Start(new ProcessStartInfo
                        {
                            FileName = appUrl,
                            UseShellExecute = true,
                        });
                        if (autoCloseMs > 0)
                        {
                            Thread.Sleep(autoCloseMs);
                        }
                        else
                        {
                            WaitForUiSessionEnd(port, token, sidecar, true);
                        }
                    }
                }

                RequestShutdown(port, token);
                if (!sidecar.WaitForExit(3500))
                {
                    try { sidecar.Kill(); } catch { }
                    sidecar.WaitForExit(2000);
                }

                if (!string.IsNullOrEmpty(resultFile))
                {
                    var result = new Dictionary<string, object>
                    {
                        { "job_object_assigned", jobAssigned },
                        { "ready_port", port },
                        { "sidecar_pid", sidecarPid },
                        { "health_status", healthStatus },
                        { "edge_launched", edgeLaunched },
                        { "ui_dir", uiDir },
                        { "data_dir", dataDir },
                    };
                    File.WriteAllText(resultFile, serializer.Serialize(result), Utf8NoBom);
                }

                return 0;
            }
            finally
            {
                if (edgeProc != null && !edgeProc.HasExited)
                {
                    try { edgeProc.Kill(); } catch { }
                }
                if (sidecar != null && !sidecar.HasExited)
                {
                    try { sidecar.Kill(); } catch { }
                }
                if (job != IntPtr.Zero)
                {
                    NativeJobObject.CloseHandle(job);
                }
            }
        }
    }
}

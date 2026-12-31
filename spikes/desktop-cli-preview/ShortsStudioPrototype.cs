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

namespace ShortsStudioSpike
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
            return AssignProcessToJobObject(job, process.Handle);
        }
    }

    internal static class Program
    {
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

        private static string FindEdgeExe()
        {
            string[] candidates = new[]
            {
                @"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                @"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            };
            foreach (string path in candidates)
            {
                if (File.Exists(path))
                {
                    return path;
                }
            }
            return null;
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

        private static int PollHealth(int port, string token, int timeoutMs)
        {
            DateTime deadline = DateTime.UtcNow.AddMilliseconds(timeoutMs);
            while (DateTime.UtcNow < deadline)
            {
                try
                {
                    var req = (HttpWebRequest)WebRequest.Create(string.Format("http://127.0.0.1:{0}/api/health", port));
                    req.Method = "GET";
                    req.Timeout = 1000;
                    req.Headers["X-Studio-Token"] = token;
                    using (var resp = (HttpWebResponse)req.GetResponse())
                    {
                        if ((int)resp.StatusCode == 200)
                        {
                            return 200;
                        }
                    }
                }
                catch
                {
                    Thread.Sleep(50);
                }
            }
            return 0;
        }

        private static int ProbeRange206(int port, string token)
        {
            var req = (HttpWebRequest)WebRequest.Create(string.Format("http://127.0.0.1:{0}/media/master", port));
            req.Method = "GET";
            req.Timeout = 2000;
            req.Headers["X-Studio-Token"] = token;
            req.AddRange(0, 511);
            using (var resp = (HttpWebResponse)req.GetResponse())
            {
                return (int)resp.StatusCode;
            }
        }

        private static void RequestShutdown(int port, string token)
        {
            try
            {
                var req = (HttpWebRequest)WebRequest.Create(string.Format("http://127.0.0.1:{0}/api/shutdown", port));
                req.Method = "POST";
                req.Timeout = 1500;
                req.Headers["X-Studio-Token"] = token;
                req.ContentType = "application/json";
                byte[] empty = Encoding.UTF8.GetBytes("{}");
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

        [STAThread]
        public static int Main(string[] args)
        {
            bool smokeNoBrowser = false;
            bool probeEdge = false;
            int autoCloseMs = 0;
            string pythonExe = "python";
            string serverScript = "";
            string mediaPath = "";
            string userDataDir = Path.Combine(Path.GetTempPath(), "ShortsStudioSpikeProfile");
            string resultFile = "";

            for (int i = 0; i < args.Length; i++)
            {
                string a = args[i];
                if (a == "--smoke-no-browser") smokeNoBrowser = true;
                else if (a == "--probe-edge") probeEdge = true;
                else if (a == "--auto-close-ms" && i + 1 < args.Length) autoCloseMs = int.Parse(args[++i]);
                else if (a == "--python" && i + 1 < args.Length) pythonExe = args[++i];
                else if (a == "--server" && i + 1 < args.Length) serverScript = args[++i];
                else if (a == "--media" && i + 1 < args.Length) mediaPath = args[++i];
                else if (a == "--user-data-dir" && i + 1 < args.Length) userDataDir = args[++i];
                else if (a == "--result-file" && i + 1 < args.Length) resultFile = args[++i];
            }

            if (string.IsNullOrEmpty(serverScript))
            {
                return 2;
            }

            string token = GenerateToken();
            IntPtr job = NativeJobObject.CreateKillOnCloseJob();
            Process sidecar = null;
            Process edgeProc = null;
            var serializer = new JavaScriptSerializer();

            try
            {
                var sidecarArgs = new StringBuilder();
                sidecarArgs.Append(QuoteArg(serverScript)).Append(" serve --port 0 --token ").Append(QuoteArg(token));
                if (!string.IsNullOrEmpty(mediaPath))
                {
                    sidecarArgs.Append(" --media ").Append(QuoteArg(mediaPath));
                }

                var psi = new ProcessStartInfo
                {
                    FileName = pythonExe,
                    Arguments = sidecarArgs.ToString(),
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                    StandardOutputEncoding = Encoding.UTF8,
                    StandardErrorEncoding = Encoding.UTF8,
                };

                sidecar = Process.Start(psi);
                if (sidecar == null)
                {
                    return 3;
                }

                bool assigned = NativeJobObject.Assign(job, sidecar);
                string readyLine = sidecar.StandardOutput.ReadLine();
                if (string.IsNullOrEmpty(readyLine))
                {
                    return 4;
                }

                var readyObj = serializer.Deserialize<Dictionary<string, object>>(readyLine);
                int port = Convert.ToInt32(readyObj["port"]);
                int sidecarPid = Convert.ToInt32(readyObj["pid"]);

                int healthStatus = PollHealth(port, token, 5000);
                if (healthStatus != 200)
                {
                    return 5;
                }

                int rangeStatus = ProbeRange206(port, token);
                bool edgeLaunched = false;
                bool isolatedProfileUsed = false;

                if (probeEdge || !smokeNoBrowser)
                {
                    string edgeExe = FindEdgeExe();
                    if (string.IsNullOrEmpty(edgeExe))
                    {
                        return 6;
                    }
                    Directory.CreateDirectory(userDataDir);
                    isolatedProfileUsed = true;
                    string appUrl = string.Format("http://127.0.0.1:{0}/?token={1}", port, token);
                    string edgeArgs = string.Format(
                        "--app={0} --user-data-dir={1} --no-first-run --no-default-browser-check --new-window --window-size=1280,820",
                        QuoteArg(appUrl),
                        QuoteArg(userDataDir)
                    );
                    var edgePsi = new ProcessStartInfo
                    {
                        FileName = edgeExe,
                        Arguments = edgeArgs,
                        UseShellExecute = false,
                    };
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
                        }
                    }
                }

                RequestShutdown(port, token);
                if (!sidecar.WaitForExit(3000))
                {
                    sidecar.Kill();
                    sidecar.WaitForExit(2000);
                }

                if (!string.IsNullOrEmpty(resultFile))
                {
                    var result = new Dictionary<string, object>
                    {
                        { "job_object_assigned", assigned },
                        { "ready_port", port },
                        { "sidecar_pid", sidecarPid },
                        { "health_status", healthStatus },
                        { "range_status", rangeStatus },
                        { "edge_launched", edgeLaunched },
                        { "isolated_profile_used", isolatedProfileUsed },
                    };
                    var utf8NoBom = new UTF8Encoding(false);
                    File.WriteAllText(resultFile, serializer.Serialize(result), utf8NoBom);
                }

                return 0;
            }
            finally
            {
                if (edgeProc != null && !edgeProc.HasExited)
                {
                    try { edgeProc.Kill(); } catch { }
                }
                NativeJobObject.CloseHandle(job);
            }
        }
    }
}

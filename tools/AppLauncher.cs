// Hosts the bundled Python in this process: Windows pins this EXE and its icon.
using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows.Forms;

static class AppLauncher {
    const uint LOAD_LIBRARY_SEARCH_DEFAULT_DIRS = 0x00001000;
    const uint LOAD_LIBRARY_SEARCH_USER_DIRS = 0x00000400;

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern IntPtr LoadLibraryEx(string file, IntPtr reserved, uint flags);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool SetDefaultDllDirectories(uint directoryFlags);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern IntPtr AddDllDirectory(string directory);
    [DllImport("kernel32.dll", CharSet = CharSet.Ansi)]
    static extern IntPtr GetProcAddress(IntPtr module, string name);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    delegate void SetPythonHome(IntPtr home);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    delegate int PythonMain(int argc, IntPtr argv);

    [STAThread]
    static int Main(string[] args) {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string runtime = Path.Combine(root, ".runtime");
        IntPtr home = IntPtr.Zero, argv = IntPtr.Zero;
        IntPtr[] strings = null;
        try {
            string dll = File.ReadAllText(Path.Combine(runtime, "python-dll.txt")).Trim();
            string extensions = Path.Combine(runtime, "DLLs");
            if (!SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_DEFAULT_DIRS | LOAD_LIBRARY_SEARCH_USER_DIRS)
                    || AddDllDirectory(runtime) == IntPtr.Zero
                    || (Directory.Exists(extensions) && AddDllDirectory(extensions) == IntPtr.Zero)) {
                throw new Exception("无法配置本地扩展库路径，错误 " + Marshal.GetLastWin32Error());
            }
            IntPtr module = LoadLibraryEx(Path.Combine(runtime, dll), IntPtr.Zero, 8);
            if (module == IntPtr.Zero) throw new Exception("无法加载本地运行环境，错误 " + Marshal.GetLastWin32Error());
            var setHome = (SetPythonHome)Marshal.GetDelegateForFunctionPointer(GetProcAddress(module, "Py_SetPythonHome"), typeof(SetPythonHome));
            var main = (PythonMain)Marshal.GetDelegateForFunctionPointer(GetProcAddress(module, "Py_Main"), typeof(PythonMain));
            home = Marshal.StringToHGlobalUni(runtime);
            setHome(home);
            string[] values = new string[args.Length + 5];
            values[0] = File.Exists(Path.Combine(root, "DesktopTodo.exe"))
                ? Path.Combine(root, "DesktopTodo.exe")
                : Path.Combine(root, "桌面日程.exe");
            values[1] = "-E"; // Ignore machine-specific PYTHONHOME/PYTHONPATH.
            values[2] = "-s";
            values[3] = "-B";
            values[4] = Path.Combine(root, "start.pyw");
            Array.Copy(args, 0, values, 5, args.Length);
            strings = new IntPtr[values.Length];
            argv = Marshal.AllocHGlobal(IntPtr.Size * values.Length);
            for (int i = 0; i < values.Length; i++) {
                strings[i] = Marshal.StringToHGlobalUni(values[i]);
                Marshal.WriteIntPtr(argv, i * IntPtr.Size, strings[i]);
            }
            Directory.SetCurrentDirectory(root);
            return main(values.Length, argv);
        } catch (Exception error) {
            MessageBox.Show("桌面日程启动失败：\n" + error.Message + "\n请在项目目录运行 tools\\build_app.ps1 修复运行环境。", "桌面日程", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        } finally {
            if (strings != null) foreach (IntPtr value in strings) if (value != IntPtr.Zero) Marshal.FreeHGlobal(value);
            if (argv != IntPtr.Zero) Marshal.FreeHGlobal(argv);
            if (home != IntPtr.Zero) Marshal.FreeHGlobal(home);
        }
    }
}

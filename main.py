import sys
import os

# === FILE LOGGING — ghi mọi output vào latest.log, tự clear mỗi lần mở ===
def _setup_file_logging():
    """Thiết lập ghi log vào file latest.log cạnh file exe/script."""
    import io
    import datetime
    
    # Xác định thư mục chứa exe (PyInstaller) hoặc script
    if getattr(sys, 'frozen', False):
        _app_dir = os.path.dirname(sys.executable)
    else:
        _app_dir = os.path.dirname(os.path.abspath(__file__))
    
    _log_path = os.path.join(_app_dir, "latest.log")
    
    # Mở file log (clear nội dung cũ)
    try:
        _log_file = open(_log_path, "w", encoding="utf-8", buffering=1)  # line-buffered
    except Exception:
        return  # Nếu không mở được file thì bỏ qua
    
    class _TeeWriter:
        """Ghi đồng thời ra file log và console gốc (nếu có)."""
        def __init__(self, log_file, original_stream):
            self.log_file = log_file
            self.original = original_stream
            self._is_real = original_stream is not None and hasattr(original_stream, 'write')
        
        def write(self, text):
            if text:
                try:
                    ts = datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]
                    for line in text.rstrip('\n').split('\n'):
                        if line.strip():
                            self.log_file.write(f"[{ts}] {line}\n")
                except Exception:
                    try:
                        self.log_file.write(text)
                    except Exception:
                        pass
                if self._is_real:
                    try:
                        self.original.write(text)
                    except Exception:
                        pass
        
        def flush(self):
            try:
                self.log_file.flush()
            except Exception:
                pass
            if self._is_real:
                try:
                    self.original.flush()
                except Exception:
                    pass
        
        def fileno(self):
            if self._is_real and hasattr(self.original, 'fileno'):
                return self.original.fileno()
            raise io.UnsupportedOperation("fileno")
    
    # Redirect stdout và stderr
    sys.stdout = _TeeWriter(_log_file, sys.stdout)
    sys.stderr = _TeeWriter(_log_file, sys.stderr)
    
    # Ghi header
    _log_file.write(f"=== Chinese-OCR-Local Log — {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')} ===\n")
    _log_file.write(f"App dir: {_app_dir}\n")
    _log_file.write(f"Python: {sys.version}\n")
    _log_file.write(f"Frozen: {getattr(sys, 'frozen', False)}\n\n")
    
    # Bắt uncaught exception
    _orig_excepthook = sys.excepthook
    def _log_excepthook(exc_type, exc_value, exc_tb):
        import traceback
        _log_file.write(f"\n{'='*60}\n")
        _log_file.write(f"!!! UNCAUGHT EXCEPTION !!!\n")
        _log_file.write("".join(traceback.format_exception(exc_type, exc_value, exc_tb)))
        _log_file.write(f"{'='*60}\n")
        _log_file.flush()
        if _orig_excepthook:
            _orig_excepthook(exc_type, exc_value, exc_tb)
    sys.excepthook = _log_excepthook
    
    # Bắt exception trong thread
    _orig_threading_excepthook = None
    try:
        import threading
        _orig_threading_excepthook = threading.excepthook
    except AttributeError:
        pass
    
    def _thread_excepthook(args):
        import traceback
        _log_file.write(f"\n{'='*60}\n")
        _log_file.write(f"!!! THREAD EXCEPTION (thread={args.thread}) !!!\n")
        if args.exc_type and args.exc_value:
            _log_file.write("".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))
        _log_file.write(f"{'='*60}\n")
        _log_file.flush()
        if _orig_threading_excepthook:
            _orig_threading_excepthook(args)
    
    try:
        import threading
        threading.excepthook = _thread_excepthook
    except Exception:
        pass

_setup_file_logging()
# === END FILE LOGGING ===

import json
import ctypes
import threading
import queue
import tkinter as tk
from tkinter import ttk
from tkinter import messagebox
from tkinter.scrolledtext import ScrolledText
from PIL import ImageGrab
import keyboard
import pyperclip

# Force CPU mode khi chạy frozen exe (PyInstaller) để tránh GPU segfault
if getattr(sys, 'frozen', False):
    os.environ['CUDA_VISIBLE_DEVICES'] = ''

# MOCK paddlex dependency check trước khi import PaddleOCR (tránh lỗi PyInstaller thiếu metadata của package)
# Chỉ trả về fake version cho package ĐÃ CÀI nhưng thiếu metadata trong PyInstaller
import importlib.metadata as _im_meta
import importlib.util as _im_util
_orig_im_version = _im_meta.version
def _patched_im_version(name):
    try:
        return _orig_im_version(name)
    except _im_meta.PackageNotFoundError:
        # Chỉ fake version nếu module thực sự tồn tại (đã cài nhưng thiếu metadata)
        _import_name = name.replace("-", "_").replace(".", "_")
        if _im_util.find_spec(_import_name) is not None:
            return "999.0.0"
        raise  # Nếu module không tồn tại → để lỗi gốc
_im_meta.version = _patched_im_version

from paddleocr import PaddleOCR

# Post-import: Patch paddlex.utils.deps SAU khi paddleocr đã load xong
# Lúc này module đã có trong sys.modules, patch trực tiếp sẽ hoạt động
import sys as _sys
_pdx_deps = _sys.modules.get('paddlex.utils.deps')
if _pdx_deps is not None:
    # Xóa lru_cache trước (để xóa kết quả False đã cache)
    for _fn_name in ('is_dep_available', 'is_extra_available'):
        _fn = getattr(_pdx_deps, _fn_name, None)
        if _fn and hasattr(_fn, 'cache_clear'):
            try:
                _fn.cache_clear()
            except Exception:
                pass
    # Ghi đè các function kiểm tra dependency
    _pdx_deps.__dict__['require_extra'] = lambda *a, **kw: None
    _pdx_deps.__dict__['require_deps'] = lambda *a, **kw: None
    _pdx_deps.__dict__['is_dep_available'] = lambda dep, check_version=False: True
    _pdx_deps.__dict__['is_extra_available'] = lambda extra: True
import logging
from datetime import datetime
import warnings

# Tắt cảnh báo lỗi thời và log debug không cần thiết của PaddleOCR
warnings.filterwarnings("ignore", category=DeprecationWarning)
logging.getLogger("ppocr").setLevel(logging.ERROR)

SETTINGS_FILE = "settings.json"

DEFAULT_SETTINGS = {
    "ctrl": True,
    "shift": True,
    "alt": False,
    "win": False,
    "main_key": "S",
    "auto_copy": True
}

def set_dpi_awareness():
    """Thiết lập DPI Awareness để giao diện sắc nét và đo tọa độ chụp màn hình chính xác."""
    if sys.platform.startswith('win'):
        try:
            # Ưu tiên Per-monitor DPI aware
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                # Fallback sang System DPI aware
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass

def load_settings():
    """Tải cài đặt từ file settings.json."""
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                loaded = json.load(f)
                # Đảm bảo giữ các giá trị mặc định cho các khóa thiếu
                return {**DEFAULT_SETTINGS, **loaded}
        except Exception:
            return DEFAULT_SETTINGS.copy()
    return DEFAULT_SETTINGS.copy()

def save_settings(settings):
    """Lưu cài đặt vào file settings.json."""
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=4, ensure_ascii=False)
    except Exception as e:
        print(f"Lỗi khi lưu cấu hình: {e}")

def get_hotkey_string(settings):
    """Tạo chuỗi phím tắt hợp lệ từ cấu hình."""
    parts = []
    if settings.get("ctrl"):
        parts.append("ctrl")
    if settings.get("shift"):
        parts.append("shift")
    if settings.get("alt"):
        parts.append("alt")
    if settings.get("win"):
        parts.append("win")
    
    main_key = settings.get("main_key", "S").lower()
    if main_key:
        parts.append(main_key)
        
    return "+".join(parts)

class FlatButton(tk.Button):
    """Nút bấm phẳng thiết kế hiện đại có hiệu ứng đổi màu khi rê chuột."""
    def __init__(self, master, text, command=None, bg="#6366f1", fg="#ffffff", hover_bg="#4f46e5", active_bg="#4338ca", font=('Segoe UI', 10, 'bold'), **kwargs):
        super().__init__(
            master, 
            text=text, 
            command=command, 
            bg=bg, 
            fg=fg, 
            activebackground=active_bg, 
            activeforeground=fg, 
            bd=0, 
            relief='flat', 
            font=font, 
            cursor='hand2',
            padx=15,
            pady=8,
            **kwargs
        )
        self.bg = bg
        self.hover_bg = hover_bg
        
        self.bind("<Enter>", self.on_enter)
        self.bind("<Leave>", self.on_leave)
        
    def on_enter(self, event):
        self.config(bg=self.hover_bg)
        
    def on_leave(self, event):
        self.config(bg=self.bg)

class KeyCaptureEntry(tk.Entry):
    """Entry box đặc biệt tự động bắt phím khi có focus và người dùng bấm phím."""
    def __init__(self, master, current_val, **kwargs):
        super().__init__(master, **kwargs)
        self.insert(0, current_val)
        self.prev_val = current_val
        # Thiết lập màu sắc và trạng thái readonly
        self.config(
            state="readonly", 
            readonlybackground="#3a3a4a", 
            fg="#ffffff", 
            justify="center",
            bd=1,
            relief="solid",
            highlightthickness=0
        )
        self.bind("<FocusIn>", self.start_recording)
        self.bind("<FocusOut>", self.stop_recording)
        self.bind("<Key>", self.record_key)
        
    def start_recording(self, event):
        val = self.get()
        if val != "...":
            self.prev_val = val
        self.config(state="normal")
        self.delete(0, tk.END)
        self.insert(0, "...")
        self.config(state="readonly")
        
    def stop_recording(self, event):
        val = self.get()
        if val == "...":
            self.config(state="normal")
            self.delete(0, tk.END)
            self.insert(0, self.prev_val)
            self.config(state="readonly")
        
    def record_key(self, event):
        key_name = event.keysym
        
        # Ánh xạ từ phím Tkinter sang tên phím chuẩn của thư viện keyboard
        mapping = {
            "space": "Space",
            "Return": "Enter",
            "Escape": "Esc",
            "BackSpace": "Backspace",
            "Delete": "Delete",
            "Insert": "Insert",
            "Home": "Home",
            "End": "End",
            "Prior": "PageUp",
            "Next": "PageDown",
            "Left": "Left",
            "Right": "Right",
            "Up": "Up",
            "Down": "Down",
            "Tab": "Tab"
        }
        
        # Bỏ qua các phím chức năng đơn lẻ vì đã có Checkbox
        if key_name in [
            "Control_L", "Control_R", 
            "Shift_L", "Shift_R", 
            "Alt_L", "Alt_R", 
            "Win_L", "Win_R", 
            "Meta_L", "Meta_R",
            "Caps_Lock", "Num_Lock", "Scroll_Lock"
        ]:
            return "break"
            
        display_name = mapping.get(key_name, key_name)
        if len(display_name) == 1:
            display_name = display_name.upper()
            
        self.config(state="normal")
        self.delete(0, tk.END)
        self.insert(0, display_name)
        self.config(state="readonly")
        
        # Lưu lại làm giá trị hợp lệ cuối cùng
        self.prev_val = display_name
        
        # Trả lại focus cho cửa sổ cha để ngừng ghi nhận
        self.master.focus()
        return "break"

class ScreenSnipper:
    """Giao diện canvas chụp màn hình dạng trong suốt phủ toàn màn hình."""
    def __init__(self, parent, on_done, on_cancel):
        self.parent = parent
        self.on_done = on_done
        self.on_cancel = on_cancel
        self.start_x = None
        self.start_y = None
        self.rect = None
        self.root = None
        self.canvas = None

    def create_snipping_window(self):
        self.root = tk.Toplevel(self.parent)
        
        # Thiết lập trong suốt và toàn màn hình
        self.root.attributes("-alpha", 0.3)
        self.root.attributes("-fullscreen", True)
        self.root.attributes("-topmost", True)
        self.root.config(cursor="cross")

        self.canvas = tk.Canvas(self.root, cursor="cross", bg="grey", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)

        self.canvas.bind("<ButtonPress-1>", self.on_button_press)
        self.canvas.bind("<B1-Motion>", self.on_move_press)
        self.canvas.bind("<ButtonRelease-1>", self.on_button_release)
        self.root.bind("<Escape>", lambda e: self.cancel_snipping())
        
        self.root.focus_force()

    def on_button_press(self, event):
        self.start_x = event.x
        self.start_y = event.y
        self.rect = self.canvas.create_rectangle(self.start_x, self.start_y, 1, 1, outline='red', width=2)

    def on_move_press(self, event):
        cur_x, cur_y = (event.x, event.y)
        self.canvas.coords(self.rect, self.start_x, self.start_y, cur_x, cur_y)

    def on_button_release(self, event):
        end_x, end_y = (event.x, event.y)
        x1 = min(self.start_x, end_x)
        y1 = min(self.start_y, end_y)
        x2 = max(self.start_x, end_x)
        y2 = max(self.start_y, end_y)

        # Ẩn cửa sổ chụp ngay lập tức
        self.root.withdraw()
        self.root.update_idletasks()

        if x2 - x1 > 5 and y2 - y1 > 5:
            # Gọi callback gửi tọa độ và đóng cửa sổ
            self.parent.after(50, lambda: self.on_done(x1, y1, x2, y2))
            self.root.destroy()
        else:
            self.cancel_snipping()

    def cancel_snipping(self):
        self.root.destroy()
        self.on_cancel()

class OCRApp:
    """Ứng dụng chính quản lý giao diện cài đặt, luồng chạy ngầm OCR và đăng ký phím tắt."""
    def __init__(self, root):
        self.root = root
        self.root.title("Cấu hình Chinese OCR Local")
        self.root.geometry("520x650")
        self.root.configure(bg="#1e1e24")
        
        # Đảm bảo không đổi kích thước tùy tiện làm hỏng layout
        self.root.resizable(False, False)
        
        # Nạp cài đặt và khởi tạo các biến lưu trữ model
        self.settings = load_settings()
        self.ocr = None
        self.ocr_lang = None
        self.was_iconified = False
        
        # Chuỗi phím tắt hiện hành
        self.hotkey_string = get_hotkey_string(self.settings)
        
        # Queue cho việc giao tiếp giữa thread phụ và Tkinter main loop (tránh lỗi Threading của Tkinter)
        self.gui_queue = queue.Queue()
        self.poll_gui_queue()
        
        # Cấu hình giao diện màu tối (Dark mode style)
        self.setup_styles()
        self.build_ui()
        
        # Đăng ký đóng ứng dụng hoàn toàn
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
        
        # Khởi chạy nạp OCR ngầm (trì hoãn 500ms để đảm bảo Tkinter mainloop đã chạy)
        self.root.after(500, self.load_ocr_async)
        
        # Đăng ký phím tắt toàn hệ thống
        self.register_global_hotkey()

    def poll_gui_queue(self):
        """Kiểm tra và thực thi các yêu cầu cập nhật giao diện từ luồng phụ."""
        try:
            while True:
                callback = self.gui_queue.get_nowait()
                try:
                    callback()
                except Exception as e:
                    print(f"Error executing GUI callback: {e}")
        except queue.Empty:
            pass
        self.root.after(50, self.poll_gui_queue)

    def safe_gui_call(self, callback):
        """Gửi yêu cầu thực thi callback trên luồng chính của Tkinter."""
        self.gui_queue.put(callback)

    def setup_styles(self):
        style = ttk.Style()
        style.theme_use('clam')
        
        # Thiết lập màu sắc Combobox
        self.root.option_add('*TCombobox*Listbox.background', '#2b2b36')
        self.root.option_add('*TCombobox*Listbox.foreground', '#ffffff')
        self.root.option_add('*TCombobox*Listbox.selectBackground', '#6366f1')
        self.root.option_add('*TCombobox*Listbox.selectForeground', '#ffffff')
        self.root.option_add('*TCombobox*Listbox.font', ('Segoe UI', 10))
        
        style.configure('TCombobox', 
                        fieldbackground='#3a3a4a', 
                        background='#3a3a4a', 
                        foreground='#ffffff', 
                        arrowcolor='#ffffff',
                        borderwidth=0)

    def build_ui(self):
        # Frame chính chứa các phần tử
        main_frame = tk.Frame(self.root, bg="#1e1e24", padx=20, pady=20)
        main_frame.pack(fill="both", expand=True)

        # 1. Header ứng dụng
        header_frame = tk.Frame(main_frame, bg="#1e1e24")
        header_frame.pack(fill="x", pady=(0, 15))
        
        title_label = tk.Label(header_frame, text="CHINESE OCR LOCAL", font=("Segoe UI", 16, "bold"), fg="#ffffff", bg="#1e1e24")
        title_label.pack(anchor="w")
        
        subtitle_label = tk.Label(header_frame, text="Chương trình chụp màn hình và trích xuất chữ Tiếng Trung cục bộ", font=("Segoe UI", 9), fg="#a0a0b0", bg="#1e1e24")
        subtitle_label.pack(anchor="w", pady=(2, 0))

        # Đường phân tách
        divider = tk.Frame(main_frame, height=2, bg="#2b2b36")
        divider.pack(fill="x", pady=(0, 15))

        # 2. Khung cài đặt phím tắt
        hotkey_card = tk.Frame(main_frame, bg="#2b2b36", padx=15, pady=15, bd=0)
        hotkey_card.pack(fill="x", pady=(0, 15))

        hotkey_title = tk.Label(hotkey_card, text="Cài đặt phím tắt chụp màn hình", font=("Segoe UI", 11, "bold"), fg="#ffffff", bg="#2b2b36")
        hotkey_title.pack(anchor="w", pady=(0, 10))

        # Khung chứa Checkbox của Ctrl, Shift, Alt, Win
        modifiers_frame = tk.Frame(hotkey_card, bg="#2b2b36")
        modifiers_frame.pack(fill="x", pady=(0, 15))

        self.ctrl_var = tk.BooleanVar(value=self.settings.get("ctrl", True))
        self.shift_var = tk.BooleanVar(value=self.settings.get("shift", True))
        self.alt_var = tk.BooleanVar(value=self.settings.get("alt", False))
        self.win_var = tk.BooleanVar(value=self.settings.get("win", False))

        ctrl_chk = tk.Checkbutton(modifiers_frame, text="Ctrl", variable=self.ctrl_var, bg="#2b2b36", fg="#ffffff", selectcolor="#1e1e24", activebackground="#2b2b36", activeforeground="#ffffff", font=("Segoe UI", 10))
        ctrl_chk.pack(side="left", padx=(0, 15))

        shift_chk = tk.Checkbutton(modifiers_frame, text="Shift", variable=self.shift_var, bg="#2b2b36", fg="#ffffff", selectcolor="#1e1e24", activebackground="#2b2b36", activeforeground="#ffffff", font=("Segoe UI", 10))
        shift_chk.pack(side="left", padx=(0, 15))

        alt_chk = tk.Checkbutton(modifiers_frame, text="Alt", variable=self.alt_var, bg="#2b2b36", fg="#ffffff", selectcolor="#1e1e24", activebackground="#2b2b36", activeforeground="#ffffff", font=("Segoe UI", 10))
        alt_chk.pack(side="left", padx=(0, 15))

        win_chk = tk.Checkbutton(modifiers_frame, text="Win", variable=self.win_var, bg="#2b2b36", fg="#ffffff", selectcolor="#1e1e24", activebackground="#2b2b36", activeforeground="#ffffff", font=("Segoe UI", 10))
        win_chk.pack(side="left", padx=(0, 15))

        # Nhập/Bắt phím chính
        main_key_frame = tk.Frame(hotkey_card, bg="#2b2b36")
        main_key_frame.pack(fill="x")

        main_key_label = tk.Label(main_key_frame, text="Nhấn vào ô và gõ phím chính:", font=("Segoe UI", 10), fg="#a0a0b0", bg="#2b2b36")
        main_key_label.pack(side="left", padx=(0, 10))

        self.main_key_entry = KeyCaptureEntry(
            main_key_frame, 
            current_val=self.settings.get("main_key", "S"),
            width=8,
            font=("Segoe UI", 10, "bold")
        )
        self.main_key_entry.pack(side="left")

        # 3. Khung cấu hình chung
        pref_card = tk.Frame(main_frame, bg="#2b2b36", padx=15, pady=15)
        pref_card.pack(fill="x", pady=(0, 15))

        pref_title = tk.Label(pref_card, text="Tùy chọn chung", font=("Segoe UI", 11, "bold"), fg="#ffffff", bg="#2b2b36")
        pref_title.pack(anchor="w", pady=(0, 10))

        lang_info = tk.Label(pref_card, text="Ngôn ngữ nhận diện: Tiếng Trung (固定)", font=("Segoe UI", 10), fg="#a0a0b0", bg="#2b2b36")
        lang_info.pack(anchor="w", pady=(0, 10))

        # Hộp kiểm tự copy
        self.copy_var = tk.BooleanVar(value=self.settings.get("auto_copy", True))
        copy_chk = tk.Checkbutton(pref_card, text="Tự động sao chép kết quả chữ vào Clipboard", variable=self.copy_var, bg="#2b2b36", fg="#ffffff", selectcolor="#1e1e24", activebackground="#2b2b36", activeforeground="#ffffff", font=("Segoe UI", 10))
        copy_chk.pack(anchor="w")

        # 4. Khung lịch sử OCR
        history_frame = tk.Frame(main_frame, bg="#1e1e24")
        history_frame.pack(fill="both", expand=True, pady=(0, 15))

        history_header = tk.Frame(history_frame, bg="#1e1e24")
        history_header.pack(fill="x", pady=(0, 5))

        history_title = tk.Label(history_header, text="Lịch sử kết quả OCR", font=("Segoe UI", 11, "bold"), fg="#ffffff", bg="#1e1e24")
        history_title.pack(side="left")

        # Nút xóa lịch sử nhỏ gọn
        clear_btn = tk.Button(history_header, text="Xóa lịch sử", command=self.clear_history, bg="#374151", fg="#ffffff", bd=0, relief="flat", font=("Segoe UI", 8), cursor="hand2", padx=8, pady=2)
        clear_btn.pack(side="right")
        clear_btn.bind("<Enter>", lambda e: clear_btn.config(bg="#4b5563"))
        clear_btn.bind("<Leave>", lambda e: clear_btn.config(bg="#374151"))

        # Khung text dạng cuộn
        self.history_text = ScrolledText(history_frame, height=6, bg="#2b2b36", fg="#ffffff", insertbackground="#ffffff", bd=0, relief="flat", font=("Segoe UI", 10), padx=8, pady=8)
        self.history_text.pack(fill="both", expand=True)
        self.history_text.insert(tk.END, "--- Lịch sử trống ---\n\n")
        self.history_text.config(state="disabled")

        # 5. Khu vực nút thao tác dưới cùng
        actions_frame = tk.Frame(main_frame, bg="#1e1e24")
        actions_frame.pack(fill="x")

        save_btn = FlatButton(actions_frame, text="Lưu cài đặt", command=self.save_settings_action, bg="#6366f1", hover_bg="#4f46e5", active_bg="#4338ca")
        save_btn.pack(side="left")

        minimize_btn = FlatButton(actions_frame, text="Thu nhỏ xuống thanh tác vụ", command=self.minimize_to_tray, bg="#374151", hover_bg="#4b5563", active_bg="#1f2937")
        minimize_btn.pack(side="right")

        # 6. Thanh trạng thái dưới đáy cửa sổ
        self.status_var = tk.StringVar(value="Đang khởi động ứng dụng...")
        self.status_bar = tk.Label(self.root, textvariable=self.status_var, bd=1, relief="flat", anchor="w", bg="#18181f", fg="#a0a0b0", font=("Segoe UI", 9), padx=10, pady=5)
        self.status_bar.pack(side="bottom", fill="x")

    def register_global_hotkey(self):
        """Đăng ký phím tắt toàn hệ thống sử dụng thư viện keyboard."""
        try:
            keyboard.add_hotkey(self.hotkey_string, self.on_hotkey_pressed)
            print(f"[+] Đã đăng ký phím tắt: {self.hotkey_string.upper()}")
        except Exception as e:
            self.status_var.set(f"Lỗi phím tắt '{self.hotkey_string.upper()}': {e}")
            messagebox.showerror("Lỗi phím tắt", f"Không thể đăng ký phím tắt {self.hotkey_string.upper()}: {e}\nVui lòng thiết lập lại phím khác.")

    def on_hotkey_pressed(self):
        """Hàm callback khi nhấn phím tắt, chuyển tiếp luồng chính Tkinter mở màn hình chụp."""
        self.safe_gui_call(self.start_snipping)

    def start_snipping(self):
        """Ẩn giao diện chính và hiển thị vùng chụp ảnh màn hình."""
        self.was_iconified = (self.root.state() == "iconic")
        self.root.withdraw()
        self.root.update()
        
        # Mở màn hình trong suốt
        snipper = ScreenSnipper(self.root, self.on_snipping_done, self.on_snipping_cancel)
        snipper.create_snipping_window()

    def on_snipping_cancel(self):
        """Khôi phục trạng thái cửa sổ khi hủy chụp màn hình."""
        if self.was_iconified:
            self.root.iconify()
        else:
            self.root.deiconify()

    def on_snipping_done(self, x1, y1, x2, y2):
        """Nhận diện vùng chụp màn hình thành công, chụp màn hình trước khi hiển thị lại giao diện chính."""
        img = None
        try:
            # Chụp ảnh khi giao diện cài đặt vẫn còn ẩn hoàn toàn
            img = ImageGrab.grab(bbox=(x1, y1, x2, y2)).convert("RGB")
            # Lưu ảnh debug để người dùng dễ kiểm tra
            img.save("debug_capture.png")
        except Exception as e:
            err_msg = str(e)
            self.status_var.set(f"Lỗi chụp màn hình: {err_msg}")

        # Khôi phục trạng thái cửa sổ chính
        if self.was_iconified:
            self.root.iconify()
        else:
            self.root.deiconify()
        self.root.update()

        if img is not None:
            self.status_var.set("Đang phân tích OCR...")
            threading.Thread(target=self.run_ocr_process_with_img, args=(img,), daemon=True).start()

    def get_ocr_engine(self):
        """Lấy engine OCR dùng một lần (Singleton). Luôn sử dụng tiếng Trung."""
        if self.ocr is None:
            # Trong PyInstaller frozen exe, GPU inference thường crash (segfault)
            # do thiếu/xung đột CUDA DLL → force CPU mode
            use_gpu = not getattr(sys, 'frozen', False)
            print(f"[OCR] Creating engine: lang='ch', use_gpu={use_gpu}", flush=True)
            self.ocr = PaddleOCR(use_angle_cls=True, lang='ch', use_gpu=use_gpu)
        return self.ocr

    def load_ocr_async(self):
        """Tải trước model OCR trong một luồng phụ khi khởi động ứng dụng."""
        def load_thread():
            self.safe_gui_call(lambda: self.status_var.set("Đang nạp Model OCR ngầm..."))
            try:
                self.get_ocr_engine()
                self.safe_gui_call(lambda: self.status_var.set("OCR Engine sẵn sàng. Phím tắt hoạt động!"))
            except Exception as e:
                import traceback
                traceback.print_exc()
                err_msg = str(e)
                self.safe_gui_call(lambda: self.status_var.set(f"Lỗi khởi động model OCR: {err_msg}"))
                
        threading.Thread(target=load_thread, daemon=True).start()

    def run_ocr_process_with_img(self, img):
        """Hàm chạy OCR trong luồng phụ từ ảnh đã chụp trong bộ nhớ."""
        import tempfile
        temp_path = os.path.join(tempfile.gettempdir(), "_ocr_temp.png")
        try:
            # Lưu ảnh tạm vào thư mục temp của OS (tránh lỗi permission trong PyInstaller)
            print(f"[OCR] Saving temp image to: {temp_path}", flush=True)
            img.save(temp_path)
            print(f"[OCR] Temp image saved. Size: {os.path.getsize(temp_path)} bytes", flush=True)

            print("[OCR] Getting OCR engine...", flush=True)
            ocr_engine = self.get_ocr_engine()
            print(f"[OCR] Engine ready. Type: {type(ocr_engine)}", flush=True)

            # Thử dùng predict() (PaddleOCR v3.6+), fallback sang ocr()
            print(f"[OCR] Calling predict() on: {temp_path}", flush=True)
            try:
                result = ocr_engine.predict(temp_path)
            except AttributeError:
                print("[OCR] predict() not available, falling back to ocr()", flush=True)
                result = ocr_engine.ocr(temp_path)
            print(f"[OCR] Result received. Type: {type(result)}, Length: {len(result) if result else 0}", flush=True)

            text_lines = []
            if result:
                for res in result:
                    # PaddleOCR v3.6 predict() trả về OCRResult với attribute 'rec_texts'
                    if hasattr(res, 'rec_texts'):
                        text_lines.extend(list(res.rec_texts))
                    elif isinstance(res, dict) and 'rec_texts' in res:
                        text_lines.extend(list(res['rec_texts']))
                    elif isinstance(res, (list, tuple)):
                        # Fallback cho phiên bản cũ hơn (list of [box, (text, conf)])
                        for line in res:
                            if isinstance(line, (list, tuple)) and len(line) >= 2:
                                text_part = line[1]
                                if isinstance(text_part, (list, tuple)):
                                    text_lines.append(str(text_part[0]))
                                else:
                                    text_lines.append(str(text_part))

            full_text = "\n".join(text_lines)
            
            # Cập nhật kết quả về giao diện chính
            self.safe_gui_call(lambda: self.on_ocr_success(full_text))

        except Exception as e:
            import traceback
            traceback.print_exc()
            err_msg = str(e)
            self.safe_gui_call(lambda: self.status_var.set(f"Lỗi phân tích OCR: {err_msg}"))
        finally:
            # Dọn dẹp ảnh tạm
            try:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
            except Exception:
                pass

    def on_ocr_success(self, text):
        """Gọi trên luồng giao diện chính để hiển thị kết quả OCR."""
        timestamp = datetime.now().strftime("%H:%M:%S")
        
        if not text.strip():
            self.status_var.set(f"[{timestamp}] Không tìm thấy ký tự nào trong vùng đã chọn.")
            return

        # Thêm vào khung lịch sử
        self.history_text.config(state="normal")
        # Xóa dòng chào trống đầu tiên nếu có
        current_content = self.history_text.get("1.0", tk.END)
        if "--- Lịch sử trống ---" in current_content:
            self.history_text.delete("1.0", tk.END)
            
        self.history_text.insert(tk.END, f"[{timestamp}]\n{text}\n\n")
        self.history_text.see(tk.END)
        self.history_text.config(state="disabled")

        # Tự động sao chép clipboard nếu hộp kiểm được chọn
        if self.copy_var.get():
            pyperclip.copy(text)
            self.status_var.set(f"[{timestamp}] OCR thành công & Đã tự động sao chép!")
        else:
            self.status_var.set(f"[{timestamp}] OCR thành công!")

    def save_settings_action(self):
        """Lưu cấu hình đã tinh chỉnh từ UI và cấu hình lại phím tắt."""
        # Kiểm tra xem có phím chính được chọn hay chưa
        main_key = self.main_key_entry.get()
        if not main_key or main_key == "...":
            messagebox.showerror("Cài đặt phím tắt", "Vui lòng chọn phím chính!")
            return

        # Cảnh báo nếu không có phím chức năng nào được chọn
        has_modifier = self.ctrl_var.get() or self.shift_var.get() or self.alt_var.get() or self.win_var.get()
        if not has_modifier:
            confirm = messagebox.askyesno(
                "Cảnh báo phím tắt", 
                "Bạn đang chọn phím tắt không có phím bổ trợ (Ctrl/Shift/Alt/Win).\n"
                "Điều này sẽ chiếm quyền điều khiển của phím chính trên toàn bộ máy tính của bạn.\n"
                "Bạn có thực sự muốn lưu không?"
            )
            if not confirm:
                return

        new_settings = {
            "ctrl": self.ctrl_var.get(),
            "shift": self.shift_var.get(),
            "alt": self.alt_var.get(),
            "win": self.win_var.get(),
            "main_key": main_key,
            "auto_copy": self.copy_var.get()
        }

        old_hotkey = self.hotkey_string
        new_hotkey = get_hotkey_string(new_settings)

        # Lưu xuống file
        self.settings = new_settings
        save_settings(self.settings)

        # Cập nhật phím tắt nếu thay đổi
        if old_hotkey != new_hotkey:
            try:
                # Gỡ phím tắt cũ
                try:
                    keyboard.remove_hotkey(old_hotkey)
                except Exception:
                    pass
                
                # Đăng ký phím tắt mới
                self.hotkey_string = new_hotkey
                keyboard.add_hotkey(self.hotkey_string, self.on_hotkey_pressed)
                self.status_var.set(f"Đã cập nhật phím tắt: {new_hotkey.upper()}")
            except Exception as e:
                messagebox.showerror("Lỗi phím tắt", f"Không thể đổi sang phím tắt '{new_hotkey.upper()}': {e}\nĐang hoàn tác lại phím cũ.")
                # Hoàn tác
                self.hotkey_string = old_hotkey
                try:
                    keyboard.add_hotkey(self.hotkey_string, self.on_hotkey_pressed)
                except Exception:
                    pass
                return
        else:
            self.status_var.set("Đã lưu các cài đặt thành công!")

    def clear_history(self):
        """Xóa trắng khu vực hiển thị lịch sử OCR."""
        self.history_text.config(state="normal")
        self.history_text.delete("1.0", tk.END)
        self.history_text.insert(tk.END, "--- Lịch sử trống ---\n\n")
        self.history_text.config(state="disabled")
        self.status_var.set("Đã xóa lịch sử OCR.")

    def minimize_to_tray(self):
        """Thu nhỏ cửa sổ xuống thanh tác vụ."""
        self.root.iconify()
        self.status_var.set("Đã thu nhỏ! Bấm tổ hợp phím tắt để chụp màn hình mọi lúc.")

    def on_closing(self):
        """Đóng ứng dụng ngay lập tức khi nhấp nút X."""
        try:
            keyboard.clear_all_hotkeys()
        except Exception:
            pass
        self.root.destroy()
        sys.exit(0)

if __name__ == "__main__":
    # Thiết lập DPI Awareness trước khi tạo cửa sổ GUI
    set_dpi_awareness()
    
    # Tạo cửa sổ chính và khởi động
    root = tk.Tk()
    app = OCRApp(root)
    root.mainloop()
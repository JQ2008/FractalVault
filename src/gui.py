import os, gc, time, socket, threading, subprocess
from PIL import Image, ImageTk
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from src.encoder import encode_path
from src.decoder import decode_stream
from src.vault_utils import KeepAwake, verify_vault_integrity

def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

class VideoPreviewWindow:
    def __init__(self, parent, mkv_path):
        self.win = tk.Toplevel(parent)
        self.win.title(f"FractalVault Player — {os.path.basename(mkv_path)}")
        self.win.geometry("820x500")
        self.win.resizable(False, False)
        self.running = True
        self.win.protocol("WM_DELETE_WINDOW", self.close)

        self.canvas = tk.Label(self.win, bg="black")
        self.canvas.pack(fill="both", expand=True)
        ttk.Label(self.win, text="Looping Lossless FFV1 Fractal Carrier (Close window to stop)", padding=4).pack(side="bottom")

        threading.Thread(target=self.stream_loop, args=(mkv_path,), daemon=True).start()

    def stream_loop(self, mkv_path):
        w, h = 800, 450
        frame_bytes = w * h * 3
        while self.running:
            proc = subprocess.Popen(
                ["ffmpeg", "-v", "error", "-i", mkv_path, "-vf", f"scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                stdout=subprocess.PIPE
            )
            while self.running:
                raw = proc.stdout.read(frame_bytes)
                if len(raw) < frame_bytes:
                    break
                img = Image.frombytes("RGB", (w, h), raw)
                photo = ImageTk.PhotoImage(img)
                self.win.after(0, self.update_frame, photo)
                time.sleep(0.033)
            proc.stdout.close()
            proc.wait()

    def update_frame(self, photo):
        if self.running:
            self.canvas.configure(image=photo)
            self.canvas.image = photo

    def close(self):
        self.running = False
        self.win.destroy()

class FractalVaultApp:
    def __init__(self, root):
        self.root = root
        self.root.title("FractalVault v2.0 — Hardened Fractal Steganography Suite")
        self.root.geometry("580x610")
        self.root.resizable(False, False)

        notebook = ttk.Notebook(root)
        notebook.pack(fill="both", expand=True, padx=10, pady=10)

        self.tab_enc = ttk.Frame(notebook, padding=15)
        self.tab_dec = ttk.Frame(notebook, padding=15)
        self.tab_lan = ttk.Frame(notebook, padding=15)
        notebook.add(self.tab_enc, text="  Lock (Hide Files)  ")
        notebook.add(self.tab_dec, text="  Unlock (Extract)  ")
        notebook.add(self.tab_lan, text="  Direct LAN Stream  ")

        self.build_encode_tab()
        self.build_decode_tab()
        self.build_lan_tab()

        self.status_var = tk.StringVar(value=f"Ready | Local IP: {get_local_ip()}")
        ttk.Label(root, textvariable=self.status_var, relief="sunken", anchor="w", padding=5).pack(fill="x", side="bottom")

    def build_encode_tab(self):
        f = self.tab_enc
        self.enc_src = tk.StringVar()
        self.enc_out = tk.StringVar(value=os.path.expanduser("~/Desktop/fractal_vault.mkv"))
        self.enc_pass = tk.StringVar()
        self.enc_4k = tk.BooleanVar(value=False)
        self.enc_dual = tk.BooleanVar(value=False)
        self.enc_opus = tk.BooleanVar(value=False)
        self.decoy_src = tk.StringVar()
        self.decoy_pass = tk.StringVar()

        ttk.Label(f, text="1. Secret File or Folder to Hide:", font=("Sans", 10, "bold")).pack(anchor="w")
        r1 = ttk.Frame(f); r1.pack(fill="x", pady=(2, 8))
        ttk.Entry(r1, textvariable=self.enc_src).pack(side="left", fill="x", expand=True)
        ttk.Button(r1, text="File", width=6, command=lambda: self.enc_src.set(filedialog.askopenfilename() or self.enc_src.get())).pack(side="left", padx=2)
        ttk.Button(r1, text="Folder", width=7, command=lambda: self.enc_src.set(filedialog.askdirectory() or self.enc_src.get())).pack(side="left")

        ttk.Label(f, text="2. Output Fractal Video (.mkv):", font=("Sans", 10, "bold")).pack(anchor="w")
        r2 = ttk.Frame(f); r2.pack(fill="x", pady=(2, 8))
        ttk.Entry(r2, textvariable=self.enc_out).pack(side="left", fill="x", expand=True)
        ttk.Button(r2, text="Save As", width=8, command=lambda: self.enc_out.set(filedialog.asksaveasfilename(defaultextension=".mkv") or self.enc_out.get())).pack(side="left", padx=2)

        ttk.Label(f, text="3. Master Password (AES-256 + Pixel Scatter):", font=("Sans", 10, "bold")).pack(anchor="w")
        ttk.Entry(f, textvariable=self.enc_pass, show="*").pack(fill="x", pady=(2, 8))

        opts = ttk.Frame(f); opts.pack(fill="x", pady=4)
        ttk.Checkbutton(opts, text="4K Resolution (Higher Capacity)", variable=self.enc_4k).pack(side="left")
        ttk.Checkbutton(opts, text="Plausible Deniability (Add Decoy)", variable=self.enc_dual, command=self.toggle_decoy).pack(side="right")
        opts2 = ttk.Frame(f); opts2.pack(fill="x", pady=(0, 4))
        ttk.Checkbutton(opts2, text="Opus Ultra-Compact Mode (Shrink Audio 4x-8x in RAM)", variable=self.enc_opus).pack(side="left")

        self.decoy_frame = ttk.LabelFrame(f, text="Decoy Volume (Optional)", padding=8)
        ttk.Label(self.decoy_frame, text="Harmless Decoy File or Folder:").pack(anchor="w")
        r3 = ttk.Frame(self.decoy_frame); r3.pack(fill="x", pady=2)
        ttk.Entry(r3, textvariable=self.decoy_src).pack(side="left", fill="x", expand=True)
        ttk.Button(r3, text="File", width=6, command=lambda: self.decoy_src.set(filedialog.askopenfilename() or self.decoy_src.get())).pack(side="left", padx=2)
        ttk.Button(r3, text="Folder", width=7, command=lambda: self.decoy_src.set(filedialog.askdirectory() or self.decoy_src.get())).pack(side="left")
        ttk.Label(self.decoy_frame, text="Decoy Password:").pack(anchor="w")
        ttk.Entry(self.decoy_frame, textvariable=self.decoy_pass, show="*").pack(fill="x", pady=2)

        enc_row = ttk.Frame(f); enc_row.pack(fill="x", pady=12)
        self.btn_enc = ttk.Button(enc_row, text="Generate Encrypted Fractal Video", command=self.run_encode)
        self.btn_enc.pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 4))
        self.btn_cancel = ttk.Button(enc_row, text="Cancel", command=self.cancel_encode, state="disabled")
        self.btn_cancel.pack(side="right", ipady=6)

    def toggle_decoy(self):
        if self.enc_dual.get():
            self.decoy_frame.pack(fill="x", pady=6)
        else:
            self.decoy_frame.pack_forget()
    def build_decode_tab(self):
        f = self.tab_dec
        self.dec_src = tk.StringVar()
        self.dec_out = tk.StringVar(value=os.path.expanduser("~/Desktop/unlocked_files"))
        self.dec_pass = tk.StringVar()

        ttk.Label(f, text="1. Select FractalVault Video (.mkv):", font=("Sans", 10, "bold")).pack(anchor="w")
        r1 = ttk.Frame(f); r1.pack(fill="x", pady=(2, 10))
        ttk.Entry(r1, textvariable=self.dec_src).pack(side="left", fill="x", expand=True)
        ttk.Button(r1, text="Browse", command=lambda: self.dec_src.set(filedialog.askopenfilename(filetypes=[("MKV Video", "*.mkv")]) or self.dec_src.get())).pack(side="left", padx=2)

        ttk.Label(f, text="2. Destination Folder for Extracted Files:", font=("Sans", 10, "bold")).pack(anchor="w")
        r2 = ttk.Frame(f); r2.pack(fill="x", pady=(2, 10))
        ttk.Entry(r2, textvariable=self.dec_out).pack(side="left", fill="x", expand=True)
        ttk.Button(r2, text="Browse", command=lambda: self.dec_out.set(filedialog.askdirectory() or self.dec_out.get())).pack(side="left", padx=2)

        ttk.Label(f, text="3. Password (Real or Decoy):", font=("Sans", 10, "bold")).pack(anchor="w")
        ttk.Entry(f, textvariable=self.dec_pass, show="*").pack(fill="x", pady=(2, 12))

        btn_row = ttk.Frame(f); btn_row.pack(fill="x", pady=12)
        self.btn_dec = ttk.Button(btn_row, text="Unlock & Verify SHA-256", command=self.run_decode)
        self.btn_dec.pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 4))
        self.btn_verify = ttk.Button(btn_row, text="Verify Vault", command=self.run_verify)
        self.btn_verify.pack(side="right", ipady=6, padx=(4, 0))
        ttk.Button(btn_row, text="Preview Video", command=self.preview_video).pack(side="right", ipady=6)

    def build_lan_tab(self):
        f = self.tab_lan
        send_box = ttk.LabelFrame(f, text="Send Live Fractal Stream (Zero-Disk)", padding=10)
        send_box.pack(fill="x", pady=(0, 12))

        self.lan_src = tk.StringVar()
        self.lan_target = tk.StringVar(value="192.168.1.50:9000")
        self.lan_send_pass = tk.StringVar()
        self.lan_send_token = tk.StringVar()

        r1 = ttk.Frame(send_box); r1.pack(fill="x", pady=2)
        ttk.Label(r1, text="File/Folder:", width=12).pack(side="left")
        ttk.Entry(r1, textvariable=self.lan_src).pack(side="left", fill="x", expand=True)
        ttk.Button(r1, text="Pick", width=6, command=lambda: self.lan_src.set(filedialog.askopenfilename() or filedialog.askdirectory() or self.lan_src.get())).pack(side="left", padx=2)

        r2 = ttk.Frame(send_box); r2.pack(fill="x", pady=2)
        ttk.Label(r2, text="Target IP:Port:", width=12).pack(side="left")
        ttk.Entry(r2, textvariable=self.lan_target).pack(side="left", fill="x", expand=True)

        r3 = ttk.Frame(send_box); r3.pack(fill="x", pady=2)
        ttk.Label(r3, text="Password:", width=12).pack(side="left")
        ttk.Entry(r3, textvariable=self.lan_send_pass, show="*").pack(side="left", fill="x", expand=True)

        r3b = ttk.Frame(send_box); r3b.pack(fill="x", pady=2)
        ttk.Label(r3b, text="Stream Token:", width=12).pack(side="left")
        ttk.Entry(r3b, textvariable=self.lan_send_token, show="*").pack(side="left", fill="x", expand=True)

        self.btn_lan_send = ttk.Button(send_box, text="Beam Live Stream Over Network", command=self.run_lan_send)
        self.btn_lan_send.pack(fill="x", pady=(6, 0))

        recv_box = ttk.LabelFrame(f, text=f"Receive Live Stream (Your IP: {get_local_ip()})", padding=10)
        recv_box.pack(fill="x")

        self.lan_out = tk.StringVar(value=os.path.expanduser("~/Desktop/lan_received"))
        self.lan_port = tk.StringVar(value="9000")
        self.lan_recv_pass = tk.StringVar()
        self.lan_recv_token = tk.StringVar()

        r4 = ttk.Frame(recv_box); r4.pack(fill="x", pady=2)
        ttk.Label(r4, text="Save Folder:", width=12).pack(side="left")
        ttk.Entry(r4, textvariable=self.lan_out).pack(side="left", fill="x", expand=True)
        ttk.Button(r4, text="Browse", width=7, command=lambda: self.lan_out.set(filedialog.askdirectory() or self.lan_out.get())).pack(side="left", padx=2)

        r5 = ttk.Frame(recv_box); r5.pack(fill="x", pady=2)
        ttk.Label(r5, text="Listen Port:", width=12).pack(side="left")
        ttk.Entry(r5, textvariable=self.lan_port, width=10).pack(side="left")
        ttk.Label(r5, text="  Password:").pack(side="left")
        ttk.Entry(r5, textvariable=self.lan_recv_pass, show="*").pack(side="left", fill="x", expand=True, padx=(4, 0))

        r5b = ttk.Frame(recv_box); r5b.pack(fill="x", pady=2)
        ttk.Label(r5b, text="Stream Token:", width=12).pack(side="left")
        ttk.Entry(r5b, textvariable=self.lan_recv_token, show="*").pack(side="left", fill="x", expand=True)

        self.btn_lan_recv = ttk.Button(recv_box, text="Start Listening for Stream", command=self.run_lan_recv)
        self.btn_lan_recv.pack(fill="x", pady=(6, 0))

    def make_eta_cb(self, label):
        t0 = time.time()
        def cb(done, total):
            elapsed = max(0.001, time.time() - t0)
            pct = min(99.9, (done / total) * 100.0)
            speed = done / elapsed
            eta = int((total - done) / speed) if speed > 0 else 0
            mins, secs = divmod(eta, 60)
            mb_s = speed / (1024 * 1024)
            msg = f"{label}: {pct:.1f}% | {mb_s:.2f} MB/s | ETA {mins:02d}:{secs:02d}"
            self.root.after(0, lambda m=msg: self.status_var.set(m))
        return cb

    def make_eta_cb(self, label):
        t0 = time.time()
        def cb(done, total):
            elapsed = max(0.001, time.time() - t0)
            pct = min(99.9, (done / total) * 100.0)
            speed = done / elapsed
            eta = int((total - done) / speed) if speed > 0 else 0
            mins, secs = divmod(eta, 60)
            mb_s = speed / (1024 * 1024)
            msg = f"{label}: {pct:.1f}% | {mb_s:.2f} MB/s | ETA {mins:02d}:{secs:02d}"
            self.root.after(0, lambda m=msg: self.status_var.set(m))
        return cb

    def run_encode(self):
        src, out, pwd = self.enc_src.get(), self.enc_out.get(), self.enc_pass.get() or None
        if not src or not out:
            messagebox.showerror("Missing Info", "Select a source file/folder and output path.")
            return
        w, h = (3840, 2160) if self.enc_4k.get() else (1920, 1080)
        d_src = self.decoy_src.get() if self.enc_dual.get() else None
        d_pwd = self.decoy_pass.get() if self.enc_dual.get() else None
        self._cancel_requested = False
        self.btn_enc.config(state="disabled")
        self.btn_cancel.config(state="normal")
        self.status_var.set("Starting encryption & calculating ETA...")
        def cancel_aware_cb(done, total):
            if getattr(self, "_cancel_requested", False):
                raise InterruptedError("Encoding cancelled by user.")
            self.make_eta_cb("Locking")(done, total)
        def task():
            try:
                use_opus = self.enc_opus.get()
                with KeepAwake():
                    encode_path(src, out, width=w, height=h, password=pwd, decoy_path=d_src, decoy_password=d_pwd, progress_cb=cancel_aware_cb, opus_compact=use_opus)
                self.root.after(0, lambda: [self.status_var.set("Done! Fractal video created."), messagebox.showinfo("Success", f"Saved to:\n{out}")])
            except InterruptedError:
                if os.path.exists(out):
                    try: os.remove(out)
                    except OSError: pass
                self.root.after(0, lambda: [self.status_var.set("Encoding cancelled and partial file cleaned up."), messagebox.showwarning("Cancelled", "Encoding stopped cleanly.")])
            except Exception as e:
                self.root.after(0, lambda: [self.status_var.set("Encoding failed."), messagebox.showerror("Error", str(e))])
            finally:
                self._busy = False; gc.collect()
                self.root.after(0, lambda: [self.btn_enc.config(state="normal"), self.btn_cancel.config(state="disabled")])
        threading.Thread(target=task, daemon=True).start()

    def cancel_encode(self):
        self._cancel_requested = True
        self.status_var.set("Cancelling after current frame...")
        self.btn_cancel.config(state="disabled")

    def run_verify(self):
        src, pwd = self.dec_src.get(), self.dec_pass.get() or None
        if not src or not os.path.exists(src):
            messagebox.showerror("Missing Info", "Select a .mkv vault file to verify.")
            return
        self.btn_verify.config(state="disabled")
        self.btn_dec.config(state="disabled")
        self.status_var.set("Running dry-run vault integrity check...")
        def task():
            try:
                verify_vault_integrity(src, password=pwd, progress_cb=self.make_eta_cb("Verifying"))
                self.root.after(0, lambda: [self.status_var.set("Vault Verified 100% Intact!"), messagebox.showinfo("Vault Healthy", "All Reed-Solomon blocks, prime sync frames, AES-GCM tags, and SHA-256 hashes verified!")])
            except Exception as e:
                self.root.after(0, lambda: [self.status_var.set("Verification failed!"), messagebox.showerror("Verification Failed", str(e))])
            finally:
                self.root.after(0, lambda: [self.btn_verify.config(state="normal"), self.btn_dec.config(state="normal")])
        threading.Thread(target=task, daemon=True).start()

    def preview_video(self):
        src = self.dec_src.get()
        if not src or not os.path.exists(src):
            src = filedialog.askopenfilename(filetypes=[("MKV Video", "*.mkv")])
            if src: self.dec_src.set(src)
        if src and os.path.exists(src):
            VideoPreviewWindow(self.root, src)

    def run_decode(self):
        src, out, pwd = self.dec_src.get(), self.dec_out.get(), self.dec_pass.get() or None
        if not src or not out:
            messagebox.showerror("Missing Info", "Select a .mkv file and destination folder.")
            return
        self.btn_dec.config(state="disabled")
        self.status_var.set("Decrypting and verifying SHA-256...")
        def task():
            try:
                decode_stream(src, out, password=pwd, progress_cb=self.make_eta_cb("Unlocking"))
                self.root.after(0, lambda: [self.status_var.set("Verified! Files extracted."), messagebox.showinfo("Verified", f"Exact SHA-256 Match!\nExtracted to:\n{out}")])
            except Exception as e:
                self.root.after(0, lambda: [self.status_var.set("Unlock failed."), messagebox.showerror("Error", str(e))])
            finally:
                self.root.after(0, lambda: self.btn_dec.config(state="normal"))
        threading.Thread(target=task, daemon=True).start()

    def run_lan_send(self):
        src, target, pwd = self.lan_src.get(), self.lan_target.get(), self.lan_send_pass.get() or None
        tok = self.lan_send_token.get() or None
        if not src or ":" not in target:
            messagebox.showerror("Missing Info", "Select a source and enter Target IP:Port.")
            return
        self.btn_lan_send.config(state="disabled")
        self.status_var.set(f"Beaming authenticated stream to {target}...")
        def task():
            try:
                encode_path(src, target, width=1920, height=1080, password=pwd, stream_mode=True, stream_token=tok)
                self.root.after(0, lambda: [self.status_var.set("LAN Stream Complete!"), messagebox.showinfo("Sent", f"Stream delivered to {target}")])
            except Exception as e:
                self.root.after(0, lambda: [self.status_var.set("Stream error."), messagebox.showerror("Error", str(e))])
            finally:
                self.root.after(0, lambda: self.btn_lan_send.config(state="normal"))
        threading.Thread(target=task, daemon=True).start()

    def run_lan_recv(self):
        out, port_s, pwd = self.lan_out.get(), self.lan_port.get(), self.lan_recv_pass.get() or None
        tok = self.lan_recv_token.get() or None
        self.btn_lan_recv.config(state="disabled")
        self.status_var.set(f"Listening on port {port_s}...")
        def task():
            try:
                decode_stream(None, out, password=pwd, listen_port=int(port_s), stream_token=tok)
                self.root.after(0, lambda: [self.status_var.set("Live stream received & verified!"), messagebox.showinfo("Received", f"Verified & extracted to:\n{out}")])
            except Exception as e:
                self.root.after(0, lambda: [self.status_var.set("Receive error."), messagebox.showerror("Error", str(e))])
            finally:
                self.root.after(0, lambda: self.btn_lan_recv.config(state="normal"))
        threading.Thread(target=task, daemon=True).start()

if __name__ == "__main__":
    root = tk.Tk()
    FractalVaultApp(root)
    root.mainloop()

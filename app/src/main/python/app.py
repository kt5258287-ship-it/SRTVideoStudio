import os, subprocess, glob, re, threading
from flask import Flask, render_template, request, jsonify, send_from_directory
from deep_translator import GoogleTranslator
from java import jclass
import yt_dlp

app = Flask(__name__)
BASE_DIR = os.path.join(os.path.expanduser("~"), "srt_data")
UPLOAD_FOLDER = os.path.join(BASE_DIR, 'uploads')
OUTPUT_FOLDER = os.path.join(BASE_DIR, 'outputs')
FONT_FOLDER = os.path.join(BASE_DIR, 'fonts')

for d in [UPLOAD_FOLDER, OUTPUT_FOLDER, FONT_FOLDER]:
    os.makedirs(d, exist_ok=True)

PROGRESS = {"percent": 0, "status": "အသင့်ဖြစ်ပါပြီ", "done": False, "result": None, "error": None}

def set_prog(p, s, done=False, res=None, err=None):
    PROGRESS.update({"percent": int(p), "status": s, "done": done, "result": res, "error": err})

def get_bins():
    Python = jclass("com.chaquo.python.Python")
    context = Python.getPlatform().getApplication()
    ndir = context.getApplicationInfo().nativeLibraryDir
    w_bin = os.path.join(ndir, "libwhisper.so")
    f_bin = os.path.join(ndir, "libffmpeg.so")
    model_path = os.path.join(BASE_DIR, "ggml-tiny.bin")
    if not os.path.exists(model_path):
        inp = context.getAssets().open("ggml-tiny.bin")
        with open(model_path, "wb") as out:
            buf = bytearray(8192)
            while True:
                n = inp.read(buf)
                if n <= 0: break
                out.write(buf[:n])
        inp.close()
    return w_bin, f_bin, model_path

def run_ffmpeg(args_list, track_dur=0):
    _, f_bin, _ = get_bins()
    cmd = [f_bin] + args_list
    if track_dur > 0:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='ignore')
        for line in proc.stdout:
            m = re.search(r'time=(\d+):(\d+):(\d+)', line)
            if m:
                sec = int(m.group(1))*3600 + int(m.group(2))*60 + int(m.group(3))
                pct = min(99, int((sec / max(1, track_dur)) * 100))
                set_prog(pct, f"Video Render လုပ်နေသည်... ({pct}%)")
        proc.wait()
    else:
        subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

def get_duration(file_path):
    _, f_bin, _ = get_bins()
    res = subprocess.run([f_bin, '-i', file_path], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='ignore')
    m = re.search(r'Duration:\s*(\d+):(\d+):(\d+)', res.stdout)
    return (int(m.group(1))*3600 + int(m.group(2))*60 + int(m.group(3))) if m else 10.0

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/api/progress')
def get_progress():
    return jsonify(PROGRESS)

@app.route('/files/<folder>/<filename>')
def serve_file(folder, filename):
    return send_from_directory(OUTPUT_FOLDER if folder == 'outputs' else UPLOAD_FOLDER, filename)

@app.route('/api/extract', methods=['POST'])
def extract_srt():
    data = request.json
    url = data.get('url', '').strip()
    lang = data.get('lang', 'auto')
    if not url: return jsonify({'status': 'error', 'message': 'Link ထည့်ပါ'})

    def task():
        try:
            set_prog(10, "CC Subtitle စစ်ဆေးနေသည်...")
            for f in glob.glob(os.path.join(OUTPUT_FOLDER, 'extracted*')): os.remove(f)
            sub_langs = ['en', 'my', 'zh-Hans', 'zh-Hant'] if lang == 'auto' else [lang]
            ydl_opts_cc = {
                'skip_download': True, 'writesubtitles': True, 'writeautomaticsub': True,
                'subtitleslangs': sub_langs, 'subtitlesformat': 'srt',
                'outtmpl': os.path.join(OUTPUT_FOLDER, 'extracted.%(ext)s'),
                'extractor_args': {'youtube': {'player_client': ['android']}}, 'quiet': True
            }
            try:
                with yt_dlp.YoutubeDL(ydl_opts_cc) as ydl: ydl.download([url])
            except: pass
            
            srt_files = glob.glob(os.path.join(OUTPUT_FOLDER, 'extracted*.srt'))
            if srt_files:
                with open(srt_files[0], 'r', encoding='utf-8', errors='ignore') as f: content = f.read()
                set_prog(100, "CC Subtitle ထုတ်ယူပြီးပါပြီ", True, {'method': 'CC Extracted', 'srt': content})
                return

            set_prog(25, "အသံဖိုင် ဒေါင်းလုဒ်ဆွဲနေသည်...")
            audio_raw = os.path.join(OUTPUT_FOLDER, 'temp_audio.m4a')
            audio_wav = os.path.join(OUTPUT_FOLDER, 'temp_audio.wav')
            for f in [audio_raw, audio_wav]:
                if os.path.exists(f): os.remove(f)

            def dl_hook(d):
                if d['status'] == 'downloading':
                    total = d.get('total_bytes') or d.get('total_bytes_estimate') or 1
                    pct = 25 + int((d.get('downloaded_bytes', 0) / total) * 20)
                    set_prog(pct, f"အသံဖိုင် ဒေါင်းလုဒ်ဆွဲနေသည်... ({pct}%)")

            ydl_opts_audio = {
                'format': 'bestaudio/best', 'outtmpl': audio_raw,
                'extractor_args': {'youtube': {'player_client': ['android']}},
                'progress_hooks': [dl_hook], 'quiet': True
            }
            with yt_dlp.YoutubeDL(ydl_opts_audio) as ydl: ydl.download([url])

            if not os.path.exists(audio_raw):
                set_prog(0, "အမှားဖြစ်ပွားပါသည်", True, err="ဗီဒီယို အသံဖိုင် ဒေါင်းလုဒ်ဆွဲ၍ မရပါ")
                return

            set_prog(48, "အသံဖိုင် ပြင်ဆင်နေသည်...")
            run_ffmpeg(['-y', '-i', audio_raw, '-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', audio_wav])
            dur = get_duration(audio_wav)
            w_bin, _, model_path = get_bins()
            out_prefix = os.path.join(OUTPUT_FOLDER, 'extracted_ai')
            
            w_cmd = [w_bin, '-t', '4', '-m', model_path, '-f', audio_wav, '-osrt', '-of', out_prefix]
            if lang != 'auto': w_cmd.extend(['-l', lang])
            
            proc = subprocess.Popen(w_cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='ignore')
            for line in proc.stdout:
                m = re.search(r'-->\s*(\d+):(\d+):(\d+)', line)
                if m:
                    sec = int(m.group(1))*3600 + int(m.group(2))*60 + int(m.group(3))
                    pct = 50 + min(49, int((sec / max(1, dur)) * 50))
                    set_prog(pct, f"AI အသံဖမ်းနေသည်... ({pct}%)")
            proc.wait()

            ai_srt = out_prefix + '.srt'
            if os.path.exists(ai_srt):
                with open(ai_srt, 'r', encoding='utf-8') as f: content = f.read()
                set_prog(100, "AI ဖြင့် SRT ထုတ်ယူပြီးပါပြီ", True, {'method': 'AI Speech-to-Text', 'srt': content})
            else:
                set_prog(0, "မအောင်မြင်ပါ", True, err="SRT ထုတ်ယူ၍ မရပါ")
        except Exception as e:
            set_prog(0, "Error", True, err=str(e))

    threading.Thread(target=task).start()
    return jsonify({'status': 'started'})

@app.route('/api/translate', methods=['POST'])
def translate_srt():
    data = request.json
    srt_text = data.get('srt', '')
    target_lang = data.get('target_lang', 'my')
    def task():
        blocks = srt_text.strip().split('\n\n')
        total = max(1, len(blocks))
        translator = GoogleTranslator(source='auto', target=target_lang)
        out = []
        for i, block in enumerate(blocks):
            pct = int(((i + 1) / total) * 100)
            set_prog(pct, f"ဘာသာပြန်နေသည်... ({pct}%)")
            lines = block.split('\n')
            if len(lines) >= 3:
                try: tr = translator.translate(' '.join(lines[2:]))
                except: tr = ' '.join(lines[2:])
                out.append(f"{lines[0]}\n{lines[1]}\n{tr}")
            else: out.append(block)
        set_prog(100, "ဘာသာပြန်ပြီးပါပြီ", True, {'srt': '\n\n'.join(out)})
    threading.Thread(target=task).start()
    return jsonify({'status': 'started'})

@app.route('/api/upload', methods=['POST'])
def upload_files():
    res = {}
    if 'video' in request.files:
        v = request.files['video']
        v.save(os.path.join(UPLOAD_FOLDER, v.filename))
        res['video'] = v.filename
    if 'srt' in request.files:
        res['srt_content'] = request.files['srt'].read().decode('utf-8', errors='ignore')
    if 'font' in request.files:
        f = request.files['font']
        f.save(os.path.join(FONT_FOLDER, f.filename))
        res['font'] = f.filename
    return jsonify(res)

@app.route('/api/export_video', methods=['POST'])
def export_video():
    data = request.json
    def task():
        try:
            set_prog(5, "Video Render စတင်နေသည်...")
            in_video = os.path.join(UPLOAD_FOLDER, data.get('video'))
            temp_srt = os.path.join(OUTPUT_FOLDER, 'render_sub.srt')
            out_video = os.path.join(OUTPUT_FOLDER, 'final_export.mp4')
            with open(temp_srt, 'w', encoding='utf-8') as f: f.write(data.get('srt'))

            st = data.get('style', {})
            def hex_ass(h, a='00'):
                h = h.lstrip('#')
                return f"&H{a}{h[4:6]}{h[2:4]}{h[0:2]}&"
            p_col = hex_ass(st.get('color', '#FFFFFF'))
            bg_on = st.get('bg_enabled', False)
            b_col = hex_ass(st.get('bg_color', '#000000'), '80') if bg_on else '&H00000000&'
            f_style = f"FontName={st.get('font','Sans')},FontSize={st.get('size',20)},PrimaryColour={p_col},BackColour={b_col},BorderStyle={3 if bg_on else 1},Outline=1,Shadow=0"
            
            vf = [f"subtitles='{temp_srt}':fontsdir='{FONT_FOLDER}':force_style='{f_style}'"]
            args = ['-y', '-i', in_video]
            if data.get('bypass', False):
                vf.insert(0, "setpts=0.97*PTS,crop=iw*0.95:ih*0.95,scale=iw:ih,eq=contrast=1.05:saturation=1.08")
                args.extend(['-af', 'asetrate=44100*1.03,aresample=44100'])

            args.extend(['-vf', ','.join(vf), '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '24', '-c:a', 'aac', out_video])
            dur = get_duration(in_video)
            run_ffmpeg(args, dur)
            set_prog(100, "Export MP4 ပြီးစီးပါပြီ!", True, {'video_url': '/files/outputs/final_export.mp4'})
        except Exception as e:
            set_prog(0, "Export Error", True, err=str(e))
    threading.Thread(target=task).start()
    return jsonify({'status': 'started'})

def run_server():
    app.run(host='127.0.0.1', port=8080, threaded=True)

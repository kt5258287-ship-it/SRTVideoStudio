import os
import subprocess
import glob
from flask import Flask, render_template, request, jsonify, send_from_directory
from deep_translator import GoogleTranslator
from faster_whisper import WhisperModel

app = Flask(__name__)
BASE_DIR = os.path.join(os.path.expanduser("~"), "srt_data")
UPLOAD_FOLDER = os.path.join(BASE_DIR, 'uploads')
OUTPUT_FOLDER = os.path.join(BASE_DIR, 'outputs')
FONT_FOLDER = os.path.join(BASE_DIR, 'fonts')

for d in [UPLOAD_FOLDER, OUTPUT_FOLDER, FONT_FOLDER]:
    os.makedirs(d, exist_ok=True)

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/files/<folder>/<filename>')
def serve_file(folder, filename):
    target_dir = OUTPUT_FOLDER if folder == 'outputs' else UPLOAD_FOLDER
    return send_from_directory(target_dir, filename)

@app.route('/api/extract', methods=['POST'])
def extract_srt():
    data = request.json
    url = data.get('url', '').strip()
    lang = data.get('lang', 'auto')
    if not url:
        return jsonify({'status': 'error', 'message': 'Link ထည့်သွင်းပါ'})

    for f in glob.glob(os.path.join(OUTPUT_FOLDER, 'extracted*')):
        os.remove(f)

    sub_lang = 'en,my,zh-Hans,zh-Hant' if lang == 'auto' else lang
    cmd_cc = [
        'yt-dlp', '--extractor-args', 'youtube:player_client=android',
        '--skip-download', '--write-subs', '--write-auto-subs',
        '--sub-lang', sub_lang, '--convert-subs', 'srt',
        '-o', os.path.join(OUTPUT_FOLDER, 'extracted.%(ext)s'), url
    ]
    subprocess.run(cmd_cc, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    
    srt_files = glob.glob(os.path.join(OUTPUT_FOLDER, 'extracted*.srt'))
    if srt_files:
        with open(srt_files[0], 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
        return jsonify({'status': 'success', 'method': 'CC Extracted', 'srt': content})

    audio_raw = os.path.join(OUTPUT_FOLDER, 'temp_audio.m4a')
    if os.path.exists(audio_raw): os.remove(audio_raw)
    subprocess.run(['yt-dlp', '--extractor-args', 'youtube:player_client=android', '-f', 'bestaudio/best', '-o', audio_raw, url])

    if not os.path.exists(audio_raw):
        return jsonify({'status': 'error', 'message': 'Audio ဒေါင်းလုဒ်ဆွဲ၍ မရပါ'})

    model = WhisperModel("base", device="cpu", compute_type="int8")
    segments, _ = model.transcribe(audio_raw, language=None if lang == 'auto' else lang)
    
    def fmt_time(sec):
        h, m, s = int(sec // 3600), int((sec % 3600) // 60), int(sec % 60)
        ms = int((sec - int(sec)) * 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    srt_lines = []
    for i, seg in enumerate(segments, 1):
        srt_lines.append(f"{i}\n{fmt_time(seg.start)} --> {fmt_time(seg.end)}\n{seg.text.strip()}")
    
    return jsonify({'status': 'success', 'method': 'AI Speech-to-Text', 'srt': '\n\n'.join(srt_lines)})

@app.route('/api/translate', methods=['POST'])
def translate_srt():
    data = request.json
    srt_text = data.get('srt', '')
    target_lang = data.get('target_lang', 'my')
    blocks = srt_text.strip().split('\n\n')
    translator = GoogleTranslator(source='auto', target=target_lang)
    translated_blocks = []

    for block in blocks:
        lines = block.split('\n')
        if len(lines) >= 3:
            idx, timestamp, text = lines[0], lines[1], ' '.join(lines[2:])
            try: trans_text = translator.translate(text)
            except: trans_text = text
            translated_blocks.append(f"{idx}\n{timestamp}\n{trans_text}")
        else:
            translated_blocks.append(block)

    return jsonify({'status': 'success', 'srt': '\n\n'.join(translated_blocks)})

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

def run_server():
    app.run(host='127.0.0.1', port=8080)

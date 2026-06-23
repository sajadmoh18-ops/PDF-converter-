"""
file_converter.py — منطق التحويل (نسخة محسّنة)
يدعم: صور، صوت، فيديو، مستندات، عروض، PDF، كتب إلكترونية، ترجمات
"""

import subprocess
import os
import time
import requests
from PIL import Image, ImageOps
import tempfile


# ============================================================
# قاموس التحويلات — الصيغ المدعومة وأهدافها
# ============================================================
CONVERSION_MAP = {
    # Images
    "png": ["jpg", "jpeg", "pdf", "webp", "bmp", "tiff", "gif", "ico"],
    "jpg": ["png", "pdf", "webp", "bmp", "tiff", "gif", "ico"],
    "jpeg": ["png", "pdf", "webp", "bmp", "tiff", "gif", "ico"],
    "webp": ["png", "jpg", "jpeg", "pdf", "bmp", "tiff", "gif"],
    "bmp": ["png", "jpg", "jpeg", "pdf", "webp", "tiff"],
    "tiff": ["png", "jpg", "jpeg", "pdf", "webp", "bmp"],
    "tif": ["png", "jpg", "jpeg", "pdf", "webp", "bmp"],
    "gif": ["png", "jpg", "jpeg", "pdf", "webp", "mp4"],
    "ico": ["png", "jpg", "jpeg", "pdf"],
    "heic": ["png", "jpg", "jpeg", "pdf", "webp"],
    "svg": ["png", "jpg", "jpeg", "pdf"],
    "psd": ["png", "jpg", "jpeg", "pdf"],
    "eps": ["png", "jpg", "jpeg", "pdf"],
    # Audio
    "mp3": ["ogg", "wav", "flac", "aac", "m4a", "opus"],
    "ogg": ["mp3", "wav", "flac", "aac", "m4a"],
    "opus": ["mp3", "ogg", "wav", "flac", "aac"],
    "wav": ["mp3", "ogg", "flac", "aac", "m4a", "opus"],
    "flac": ["mp3", "ogg", "wav", "aac", "m4a"],
    "wma": ["mp3", "ogg", "wav", "flac", "aac"],
    "m4a": ["mp3", "ogg", "wav", "flac", "aac"],
    "aac": ["mp3", "ogg", "wav", "flac", "m4a"],
    "aiff": ["mp3", "ogg", "wav", "flac", "aac"],
    "amr": ["mp3", "ogg", "wav"],
    # Video
    "mp4": ["avi", "mkv", "webm", "mov", "gif", "mp3"],
    "avi": ["mp4", "mkv", "webm", "mov", "gif", "mp3"],
    "wmv": ["mp4", "mkv", "webm", "mov", "mp3"],
    "mkv": ["mp4", "avi", "webm", "mov", "gif", "mp3"],
    "3gp": ["mp4", "avi", "mkv", "webm", "mp3"],
    "3gpp": ["mp4", "avi", "mkv", "webm", "mp3"],
    "mpg": ["mp4", "avi", "mkv", "webm", "mp3"],
    "mpeg": ["mp4", "avi", "mkv", "webm", "mp3"],
    "webm": ["mp4", "avi", "mkv", "mov", "gif", "mp3"],
    "ts": ["mp4", "avi", "mkv", "webm", "mp3"],
    "mov": ["mp4", "avi", "mkv", "webm", "gif", "mp3"],
    "flv": ["mp4", "avi", "mkv", "webm", "mp3"],
    "vob": ["mp4", "avi", "mkv", "webm", "mp3"],
    # Documents
    "docx": ["pdf", "txt", "odt", "rtf"],
    "doc": ["pdf", "txt", "odt", "rtf"],
    "xlsx": ["pdf", "csv", "ods"],
    "xls": ["pdf", "csv", "ods"],
    "txt": ["pdf", "docx"],
    "rtf": ["pdf", "docx", "txt"],
    "odt": ["pdf", "docx", "txt"],
    "ods": ["pdf", "xlsx", "csv"],
    "csv": ["pdf", "xlsx"],
    "html": ["pdf", "txt"],
    # Presentations
    "pptx": ["pdf", "odp"],
    "ppt": ["pdf", "odp"],
    "pptm": ["pdf", "odp"],
    "pps": ["pdf", "odp"],
    "ppsx": ["pdf", "odp"],
    "odp": ["pdf", "pptx"],
    # PDF
    "pdf": ["docx", "txt", "jpg", "png"],
    # eBooks
    "epub": ["pdf", "mobi", "txt"],
    "mobi": ["pdf", "epub", "txt"],
    "fb2": ["pdf", "epub", "txt"],
    "djvu": ["pdf"],
    # Subtitles
    "srt": ["vtt", "ass", "txt"],
    "vtt": ["srt", "ass", "txt"],
    "ass": ["srt", "vtt", "txt"],
    "ssa": ["srt", "vtt", "txt"],
    "sub": ["srt", "vtt", "txt"],
}


# ============================================================
# فئات الصيغ — للعرض في الواجهة
# ============================================================
CATEGORY_MAP = {
    "🖼️ صور": ["png", "jpg", "jpeg", "webp", "bmp", "tiff", "tif", "gif", "ico", "heic", "svg", "psd", "eps"],
    "🎵 صوت": ["mp3", "ogg", "opus", "wav", "flac", "wma", "m4a", "aac", "aiff", "amr"],
    "🎬 فيديو": ["mp4", "avi", "wmv", "mkv", "3gp", "3gpp", "mpg", "mpeg", "webm", "ts", "mov", "flv", "vob"],
    "📄 مستندات": ["docx", "doc", "xlsx", "xls", "txt", "rtf", "odt", "ods", "csv", "html"],
    "📊 عروض": ["pptx", "ppt", "pptm", "pps", "ppsx", "odp"],
    "📚 كتب إلكترونية": ["epub", "mobi", "fb2", "djvu"],
    "💬 ترجمات": ["srt", "vtt", "ass", "ssa", "sub"],
}


def get_stats():
    """إحصائيات الصيغ المدعومة."""
    total_formats = len(CONVERSION_MAP)
    total_conversions = sum(len(v) for v in CONVERSION_MAP.values())
    return total_formats, total_conversions


def is_supported(ext):
    """هل الصيغة مدعومة؟"""
    return ext.lower() in CONVERSION_MAP


def get_targets(ext):
    """الصيغ الممكن التحويل إليها من صيغة معينة."""
    return CONVERSION_MAP.get(ext.lower(), [])


# ============================================================
# دوال التحويل
# ============================================================
def convert_file(input_path, target_format):
    """نقطة الدخول الرئيسية للتحويل."""
    try:
        ext = os.path.splitext(input_path)[1].lower().strip('.')
        base = os.path.splitext(input_path)[0]
        output_path = f"{base}.{target_format}"

        image_formats = ('png', 'jpg', 'jpeg', 'webp', 'bmp', 'tiff', 'tif', 'gif',
                         'ico', 'heic', 'svg', 'psd', 'eps')
        if ext in image_formats and target_format in image_formats + ('pdf',):
            return convert_image(input_path, output_path, target_format)

        audio_formats = ('mp3', 'ogg', 'opus', 'wav', 'flac', 'wma', 'm4a', 'aac', 'aiff', 'amr')
        video_formats = ('mp4', 'avi', 'wmv', 'mkv', '3gp', '3gpp', 'mpg', 'mpeg',
                         'webm', 'ts', 'mov', 'flv', 'vob')
        if ext in audio_formats + video_formats or target_format in audio_formats + video_formats:
            return convert_media(input_path, output_path, target_format)

        office_formats = ('docx', 'doc', 'xlsx', 'xls', 'pptx', 'ppt', 'pptm', 'pps',
                          'ppsx', 'odt', 'ods', 'odp', 'rtf', 'csv', 'html', 'txt')
        if ext in office_formats and target_format == 'pdf':
            return convert_with_libreoffice(input_path, 'pdf')
        if ext in office_formats and target_format in office_formats:
            return convert_with_libreoffice(input_path, target_format)
        if ext == 'pdf' and target_format in ('docx', 'txt'):
            return convert_pdf_to(input_path, output_path, target_format)
        if ext == 'pdf' and target_format in ('jpg', 'png'):
            return convert_pdf_to_image(input_path, output_path, target_format)

        ebook_formats = ('epub', 'mobi', 'fb2', 'djvu', 'azw3', 'lrf', 'pdb')
        if ext in ebook_formats or target_format in ebook_formats:
            return convert_ebook(input_path, output_path, target_format)

        subtitle_formats = ('srt', 'vtt', 'ass', 'ssa', 'sub')
        if ext in subtitle_formats and target_format in subtitle_formats + ('txt',):
            return convert_subtitle(input_path, output_path, target_format)

        return convert_with_libreoffice(input_path, target_format)
    except Exception as e:
        print(f"Conversion error: {e}")
        return None


def convert_image(input_path, output_path, target_format):
    """تحويل الصور باستخدام Pillow (مع Auto-orient لصور الهاتف)."""
    try:
        if target_format == 'pdf':
            img = Image.open(input_path)
            img = ImageOps.exif_transpose(img)
            if img.mode != 'RGB':
                img = img.convert('RGB')
            img.save(output_path, 'PDF', resolution=150.0)
            return output_path

        img = Image.open(input_path)
        img = ImageOps.exif_transpose(img)  # تصحيح اتجاه صور الهاتف
        if target_format in ('jpg', 'jpeg'):
            if img.mode in ('RGBA', 'P'):
                # ضع خلفية بيضاء بدل الشفافية
                bg = Image.new('RGB', img.size, (255, 255, 255))
                if img.mode == 'RGBA':
                    bg.paste(img, mask=img.split()[-1])
                else:
                    bg.paste(img.convert('RGBA'), mask=img.convert('RGBA').split()[-1])
                img = bg
            else:
                img = img.convert('RGB')
        img.save(output_path)
        return output_path
    except Exception:
        try:
            cmd = ['convert', input_path, output_path]
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=60)
            return output_path if os.path.exists(output_path) else None
        except Exception:
            return None


def convert_media(input_path, output_path, target_format):
    """تحويل صوت/فيديو باستخدام FFmpeg."""
    try:
        # إعدادات ذكية حسب الهدف
        if target_format in ('mp3',):
            cmd = ['ffmpeg', '-y', '-i', input_path, '-vn', '-ar', '44100',
                   '-ac', '2', '-b:a', '192k', output_path]
        elif target_format in ('mp4', 'mkv', 'avi', 'mov', 'webm'):
            cmd = ['ffmpeg', '-y', '-i', input_path, '-c:v', 'libx264',
                   '-preset', 'fast', '-crf', '23', '-c:a', 'aac',
                   '-b:a', '128k', '-movflags', '+faststart', output_path]
        else:
            cmd = ['ffmpeg', '-y', '-i', input_path, output_path]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=600)
        return output_path if os.path.exists(output_path) else None
    except Exception:
        return None


def convert_with_libreoffice(input_path, target_format):
    """تحويل مستندات/عروض باستخدام LibreOffice."""
    try:
        outdir = os.path.dirname(input_path) or tempfile.gettempdir()
        # إعداد HOME بشكل مؤقت حتى يشتغل LibreOffice في الحاوية
        env = os.environ.copy()
        env['HOME'] = tempfile.gettempdir()
        cmd = ['libreoffice', '--headless', '--convert-to', target_format,
               '--outdir', outdir, input_path]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=180, env=env)
        base = os.path.splitext(os.path.basename(input_path))[0]
        output_path = os.path.join(outdir, f"{base}.{target_format}")
        return output_path if os.path.exists(output_path) else None
    except Exception:
        return None


def convert_pdf_to(input_path, output_path, target_format):
    """تحويل PDF إلى Word أو Text."""
    try:
        if target_format == 'txt':
            cmd = ['pdftotext', '-layout', input_path, output_path]
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=60)
            return output_path if os.path.exists(output_path) else None
        elif target_format == 'docx':
            outdir = os.path.dirname(input_path) or tempfile.gettempdir()
            env = os.environ.copy()
            env['HOME'] = tempfile.gettempdir()
            cmd = ['libreoffice', '--headless', '--infilter=writer_pdf_import',
                   '--convert-to', 'docx', '--outdir', outdir, input_path]
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=180, env=env)
            base = os.path.splitext(os.path.basename(input_path))[0]
            result = os.path.join(outdir, f"{base}.docx")
            return result if os.path.exists(result) else None
    except Exception:
        return None


def convert_pdf_to_image(input_path, output_path, target_format):
    """تحويل أول صفحة من PDF إلى صورة."""
    try:
        prefix = output_path.replace(f'.{target_format}', '')
        cmd = ['pdftoppm', '-f', '1', '-l', '1', '-r', '150',
               f'-{target_format}', input_path, prefix]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=60)
        expected = f"{prefix}-1.{target_format}"
        if os.path.exists(expected):
            os.rename(expected, output_path)
            return output_path
        return output_path if os.path.exists(output_path) else None
    except Exception:
        return None


def convert_ebook(input_path, output_path, target_format):
    """تحويل كتب إلكترونية باستخدام Calibre."""
    try:
        cmd = ['ebook-convert', input_path, output_path]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=300)
        return output_path if os.path.exists(output_path) else None
    except Exception:
        return None


def convert_subtitle(input_path, output_path, target_format):
    """تحويل ترجمات (SRT/VTT/ASS)."""
    try:
        if target_format == 'txt':
            with open(input_path, 'r', encoding='utf-8', errors='ignore') as f:
                content = f.read()
            import re
            lines = content.split('\n')
            text_lines = []
            for line in lines:
                line = line.strip()
                if not line:
                    continue
                if line.isdigit():
                    continue
                if re.match(r'\d{2}:\d{2}', line):
                    continue
                if '-->' in line:
                    continue
                text_lines.append(line)
            with open(output_path, 'w', encoding='utf-8') as f:
                f.write('\n'.join(text_lines))
            return output_path

        cmd = ['ffmpeg', '-y', '-i', input_path, output_path]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=30)
        return output_path if os.path.exists(output_path) else None
    except Exception:
        return None


def images_to_pdf(image_paths, output_path):
    """دمج عدة صور في PDF واحد."""
    try:
        images = []
        for p in image_paths:
            if os.path.exists(p):
                img = Image.open(p)
                img = ImageOps.exif_transpose(img)
                if img.mode != 'RGB':
                    img = img.convert('RGB')
                images.append(img)
        if images:
            images[0].save(output_path, 'PDF', save_all=True,
                           append_images=images[1:], resolution=150.0)
            return output_path
        return None
    except Exception:
        return None


def compress_pdf(input_path, output_path):
    """ضغط PDF باستخدام Ghostscript."""
    try:
        cmd = [
            'gs', '-sDEVICE=pdfwrite', '-dCompatibilityLevel=1.4',
            '-dPDFSETTINGS=/ebook', '-dNOPAUSE', '-dQUIET', '-dBATCH',
            '-dColorImageResolution=150', '-dGrayImageResolution=150',
            f'-sOutputFile={output_path}', input_path
        ]
        subprocess.run(cmd, check=True, timeout=120)
        if os.path.exists(output_path):
            if os.path.getsize(output_path) < os.path.getsize(input_path):
                return output_path
        return input_path
    except Exception:
        return input_path


def url_to_pdf(url, output_path):
    """تحويل رابط إلى PDF باستخدام wkhtmltopdf."""
    try:
        cmd = ['wkhtmltopdf', '--quiet', '--no-stop-slow-scripts',
               '--javascript-delay', '3000', '--enable-local-file-access',
               url, output_path]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=60)
        return output_path if os.path.exists(output_path) else None
    except Exception:
        try:
            cmd = ['chromium', '--headless', '--disable-gpu', '--no-sandbox',
                   f'--print-to-pdf={output_path}', url]
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=60)
            return output_path if os.path.exists(output_path) else None
        except Exception:
            return None


def shorten_url(url):
    """اختصار روابط باستخدام TinyURL أو is.gd."""
    try:
        response = requests.get(
            f"https://tinyurl.com/api-create.php?url={url}", timeout=10)
        if response.status_code == 200 and response.text.startswith("http"):
            return response.text
    except Exception:
        pass
    try:
        response = requests.get(
            f"https://is.gd/create.php?format=simple&url={url}", timeout=10)
        if response.status_code == 200:
            return response.text
    except Exception:
        pass
    return None


def get_file_size(file_path):
    """حجم الملف بصيغة مقروءة."""
    if not os.path.exists(file_path):
        return "0 B"
    size = os.path.getsize(file_path)
    if size < 1024:
        return f"{size} B"
    elif size < 1024 * 1024:
        return f"{round(size / 1024, 1)} KB"
    else:
        return f"{round(size / (1024 * 1024), 2)} MB"

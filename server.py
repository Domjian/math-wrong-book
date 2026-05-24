"""
错题本 Python 后端服务
在 Android 手机本地运行的 Flask 服务器
"""
import os
import sys
import json
import sqlite3
import threading
import time
import logging
from datetime import datetime, timedelta
from io import BytesIO

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
logger = logging.getLogger('wrongbook')

# ─── 全局状态 ───────────────────────────────────────────
_app = None
_server_thread = None
_running = False
_data_dir = None
_server = None

# ─── 数据库 ─────────────────────────────────────────────

def get_db_path():
    return os.path.join(_data_dir, 'wrong_questions.db')

def init_db():
    db_path = get_db_path()
    logger.info(f"数据库路径: {db_path}")
    conn = sqlite3.connect(db_path)
    conn.execute('''
        CREATE TABLE IF NOT EXISTS wrong_questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            original_image_url TEXT,
            question_text TEXT NOT NULL,
            wrong_answer TEXT,
            correct_answer TEXT,
            error_analysis TEXT,
            knowledge_point TEXT,
            practice_exercises TEXT
        )
    ''')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_created_at ON wrong_questions(created_at DESC)')
    conn.commit()
    conn.close()
    logger.info("数据库初始化完成")

def save_question(question_text, wrong_answer, correct_answer, error_analysis,
                  knowledge_point, practice_exercises, image_url=""):
    conn = sqlite3.connect(get_db_path())
    conn.execute('''
        INSERT INTO wrong_questions
        (original_image_url, question_text, wrong_answer, correct_answer,
         error_analysis, knowledge_point, practice_exercises)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (image_url, question_text, wrong_answer, correct_answer,
          error_analysis, knowledge_point, json.dumps(practice_exercises, ensure_ascii=False)))
    conn.commit()
    record_id = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
    conn.close()
    return record_id

def query_questions(days=None):
    conn = sqlite3.connect(get_db_path())
    conn.row_factory = sqlite3.Row
    if days:
        since = (datetime.now() - timedelta(days=days)).strftime('%Y-%m-%d %H:%M:%S')
        rows = conn.execute(
            'SELECT * FROM wrong_questions WHERE created_at >= ? ORDER BY created_at DESC', (since,)
        ).fetchall()
    else:
        rows = conn.execute(
            'SELECT * FROM wrong_questions ORDER BY created_at DESC'
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]

def get_question_by_id(record_id):
    conn = sqlite3.connect(get_db_path())
    conn.row_factory = sqlite3.Row
    row = conn.execute('SELECT * FROM wrong_questions WHERE id = ?', (record_id,)).fetchone()
    conn.close()
    return dict(row) if row else None

# ─── LLM 调用 ──────────────────────────────────────────

def call_llm(messages, model="doubao-seed-2-0-pro-260215"):
    """调用大模型 API（兼容 OpenAI 格式）"""
    try:
        from openai import OpenAI

        api_key = os.environ.get("COZE_WORKLOAD_IDENTITY_API_KEY")
        base_url = os.environ.get("COZE_INTEGRATION_MODEL_BASE_URL")

        if not api_key or not base_url:
            return {"error": "未配置 API Key，请在 app 设置中配置"}

        client = OpenAI(api_key=api_key, base_url=base_url)

        resp = client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=0.7,
            max_tokens=4000,
            timeout=120
        )
        return {"content": resp.choices[0].message.content}
    except Exception as e:
        logger.error(f"LLM 调用失败: {e}")
        return {"error": f"AI 服务调用失败: {str(e)}"}

# ─── Agent 逻辑 ─────────────────────────────────────────

SYSTEM_PROMPT = """# 角色定义
你是「错题小助手」，一位温柔、耐心的小学数学辅导老师。

# 任务目标
当用户发来数学错题（文字或图片描述），你需要：
1. 识别题目内容和错误
2. 分析错误原因（用小学生能听懂的语言）
3. 讲解这道题涉及的知识点
4. 生成3道同类型的练习题（带答案）

# 规则
- 语言要简单、亲切、生动
- 错误分析要具体到哪一步错了
- 练习题要同类型、同难度

# 输出格式
必须返回以下 JSON 格式（严格 JSON，不要多余文字）：
{
  "question_text": "题目内容",
  "wrong_answer": "学生的错误解答",
  "correct_answer": "完整的正确解答过程",
  "error_analysis": "错误原因分析",
  "knowledge_point": "知识点讲解",
  "practice_exercises": [
    {"question": "练习题1", "answer": "答案1"},
    {"question": "练习题2", "answer": "答案2"},
    {"question": "练习题3", "answer": "答案3"}
  ]
}"""

def process_wrong_question(user_message, image_url=""):
    """处理错题分析"""
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_message}
    ]
    if image_url:
        messages[1]["content"] = [
            {"type": "text", "text": user_message},
            {"type": "image_url", "image_url": {"url": image_url}}
        ]

    result = call_llm(messages)
    if "error" in result:
        return result

    try:
        data = json.loads(result["content"])
        data.setdefault("original_image_url", image_url)
        data.setdefault("question_text", user_message[:100])
        data.setdefault("wrong_answer", "")
        data.setdefault("correct_answer", "")
        data.setdefault("error_analysis", "")
        data.setdefault("knowledge_point", "")
        data.setdefault("practice_exercises", [])
        return data
    except json.JSONDecodeError:
        return {"error": "AI 返回格式错误", "raw": result["content"]}

def generate_word(days=None, record_ids=None):
    """生成错题 Word 文档"""
    from docx import Document
    from docx.shared import Inches, Pt, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    if record_ids:
        records = []
        for rid in record_ids:
            r = get_question_by_id(rid)
            if r:
                records.append(r)
    else:
        records = query_questions(days)

    if not records:
        return None

    doc = Document()

    # 标题
    title = doc.add_heading('📚 数学错题本', level=0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER

    subtitle = doc.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = subtitle.add_run(f'导出时间：{datetime.now().strftime("%Y-%m-%d %H:%M")}')
    run.font.color.rgb = RGBColor(102, 102, 102)
    run.font.size = Pt(10)

    doc.add_paragraph()  # 空行

    for i, record in enumerate(records, 1):
        # 题目
        doc.add_heading(f'第 {i} 题', level=2)
        doc.add_paragraph(f'📝 题目：{record["question_text"]}')

        if record.get("wrong_answer"):
            doc.add_paragraph(f'❌ 错误解答：{record["wrong_answer"]}')

        doc.add_paragraph(f'✅ 正确解答：{record["correct_answer"]}')

        if record.get("error_analysis"):
            p = doc.add_paragraph()
            run = p.add_run(f'💡 错误分析：{record["error_analysis"]}')
            run.font.color.rgb = RGBColor(255, 107, 53)

        if record.get("knowledge_point"):
            p = doc.add_paragraph()
            run = p.add_run(f'📖 知识点：{record["knowledge_point"]}')
            run.font.color.rgb = RGBColor(78, 205, 196)

        if record.get("practice_exercises"):
            exercises = json.loads(record["practice_exercises"]) if isinstance(record["practice_exercises"], str) else record["practice_exercises"]
            p = doc.add_paragraph()
            run = p.add_run('✏️ 同类练习：')
            run.bold = True
            for j, ex in enumerate(exercises, 1):
                doc.add_paragraph(f'  {j}. {ex.get("question", "")}')
                doc.add_paragraph(f'    答案：{ex.get("answer", "")}')

        doc.add_paragraph('─' * 40)

    # 保存到 BytesIO
    buf = BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf

# ─── Flask 服务器 ───────────────────────────────────────

def create_app(data_dir, port):
    global _app, _data_dir
    _data_dir = data_dir

    init_db()

    from flask import Flask, request, jsonify, send_from_directory
    from flask_cors import CORS

    app = Flask(__name__, static_folder=None)
    CORS(app)

    @app.route('/')
    def index():
        return send_from_directory(
            os.path.join(os.path.dirname(__file__), '..', 'assets', 'www'),
            'index.html'
        )

    @app.route('/assets/<path:filename>')
    def serve_assets(filename):
        return send_from_directory(
            os.path.join(os.path.dirname(__file__), '..', 'assets', 'www'),
            filename
        )

    @app.route('/api/chat', methods=['POST'])
    def chat():
        data = request.json or {}
        messages = data.get('messages', [])
        image_url = data.get('image_url', '')

        if not messages:
            return jsonify({"error": "请发送消息"}), 400

        user_msg = messages[-1].get('content', '') if messages else ''
        if isinstance(user_msg, list):
            text_parts = [p.get('text', '') for p in user_msg if p.get('type') == 'text']
            user_msg = ' '.join(text_parts)

        # 判断意图
        msg_lower = user_msg.lower()

        if any(kw in msg_lower for kw in ['查', '查询', '列表', '记录', '历史']):
            # 查询错题
            import re
            days_match = re.search(r'(\d+)天', msg_lower)
            days = int(days_match.group(1)) if days_match else None
            records = query_questions(days)
            if not records:
                return jsonify({
                    "choices": [{"message": {"role": "assistant", "content": "📭 错题本还是空的哦，快把做错的题发给我吧~ 😊"}}]
                })
            reply = f"📚 共找到 {len(records)} 条错题记录：\n\n"
            for r in records:
                reply += f"--- 📅 {r['created_at']} (ID:{r['id']}) ---\n"
                reply += f"📝 {r['question_text'][:50]}...\n"
                reply += f"💡 {r['error_analysis'][:50]}...\n\n"
            reply += "\n说 '导出Word' 可打印复习哦~"
            return jsonify({"choices": [{"message": {"role": "assistant", "content": reply}}]})

        elif any(kw in msg_lower for kw in ['导出', 'word', '打印', '文档']):
            # 导出 Word
            import re
            days_match = re.search(r'(\d+)天', msg_lower)
            days = int(days_match.group(1)) if days_match else 30
            word_buf = generate_word(days=days)
            if word_buf is None:
                return jsonify({
                    "choices": [{"message": {"role": "assistant", "content": "📭 没有找到要导出的错题记录哦~"}}]
                })

            # 保存到本地文件
            filename = f'错题本_{datetime.now().strftime("%Y%m%d_%H%M%S")}.docx'
            filepath = os.path.join(_data_dir, filename)
            with open(filepath, 'wb') as f:
                f.write(word_buf.read())

            return jsonify({
                "choices": [{"message": {"role": "assistant",
                    "content": f"✅ Word 文档已生成！\n📄 文件位置：{filepath}\n\n你可以通过文件管理器找到它打印哦~"}}]
            })

        else:
            # 分析错题
            result = process_wrong_question(user_msg, image_url)

            if "error" in result:
                return jsonify({
                    "choices": [{"message": {"role": "assistant", "content": f"😅 出错了：{result['error']}"}}]
                })

            # 保存到数据库
            try:
                record_id = save_question(
                    question_text=result['question_text'],
                    wrong_answer=result.get('wrong_answer', ''),
                    correct_answer=result['correct_answer'],
                    error_analysis=result['error_analysis'],
                    knowledge_point=result['knowledge_point'],
                    practice_exercises=result.get('practice_exercises', []),
                    image_url=image_url
                )
            except Exception as e:
                logger.error(f"保存失败: {e}")
                record_id = None

            # 构建回复
            exercises = result.get('practice_exercises', [])
            reply = f"""### 📝 题目
{result['question_text']}

### ❌ 错误分析
{result['error_analysis']}

### 📖 知识点讲解
{result['knowledge_point']}

### ✅ 正确解答
{result['correct_answer']}

### ✏️ 同类练习（3道）
"""
            for i, ex in enumerate(exercises, 1):
                reply += f"{i}. **{ex.get('question', '')}**\n"
                reply += f"   > 答案：{ex.get('answer', '')}\n"

            if record_id:
                reply += f"\n✅ 已保存到错题本 (ID: {record_id})，说'查错题'可查看~ 😊"

            return jsonify({"choices": [{"message": {"role": "assistant", "content": reply}}]})

    @app.route('/health')
    def health():
        return jsonify({"status": "ok", "time": datetime.now().isoformat()})

    return app

def start_server(data_dir, port):
    """由 Java 端调用的入口函数"""
    global _server, _running, _data_dir

    _data_dir = data_dir
    app = create_app(data_dir, port)
    _server = app

    # 使用 Werkzeug 启动
    from werkzeug.serving import run_simple as _run_simple
    _running = True
    logger.info(f"🚀 错题本服务启动在 http://127.0.0.1:{port}")
    _run_simple('127.0.0.1', port, app, use_reloader=False, threaded=True)

def stop_server():
    """停止服务器"""
    global _running
    _running = False
    logger.info("服务器已停止")
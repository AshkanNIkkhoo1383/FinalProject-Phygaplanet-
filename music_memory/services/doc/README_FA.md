# PhygaPlanet — DJ Austin Services (Optimized)

این بسته نسخهٔ بهبودیافتهٔ پوشهٔ `services` اپلیکیشن `music_memory` است. این بسته فقط لایهٔ سرویس‌ها را جایگزین می‌کند و مدل‌های اصلی `music.Song`، `music.Genre`، `UserMusicProfile` و مدل‌های `music_memory` را دوباره تعریف نمی‌کند.

## ۱. محتویات بسته

```text
services/
├── __init__.py
├── conversations.py
├── dj_austin.py
├── document_builder.py
├── embeddings.py
├── exceptions.py
├── human_handoff.py
├── indexing.py
├── llm_client.py
├── memory_manager.py
├── mood_parser.py
├── recommendation.py
├── retriever.py
├── scope_guard.py
├── song_cards.py
└── tests.py
```

فایل‌های `README_FA.md`، `REVIEW_REPORT_FA.md`، `ARCHITECTURE.md` و `SETTINGS_EXAMPLE.py` نیز برای راه‌اندازی و مستندسازی اضافه شده‌اند.

## ۲. نصب

۱. از پوشهٔ فعلی `music_memory/services/` یک کپی پشتیبان بگیر.

۲. محتویات پوشهٔ `services/` این بسته را در مسیر زیر جایگزین کن:

```text
music_memory/services/
```

۳. فایل‌های مدل را جایگزین نکن. این نسخه با قرارداد مدل‌های قبلی نوشته شده است:

- `MusicSongMemory`
- `MusicKnowledgeDocument`
- `MusicKnowledgeChunk`
- `MusicConversation`
- `MusicMessage`
- `MusicHumanHandoffRequest`
- `music.Song`
- `music.models_extra.UserMusicProfile`
- `music.models_extra.MusicInteraction`
- `music.models_extra.FavoriteSong`

۴. تنظیمات نمونهٔ `SETTINGS_EXAMPLE.py` را با توجه به محیط خودت به `settings.py` منتقل کن. لازم نیست همهٔ گزینه‌ها را اضافه کنی؛ مقادیر پیش‌فرض در کد وجود دارند.

۵. ابتدا بررسی کن:

```powershell
python manage.py check
python manage.py test music_memory.services.tests
```

۶. سپس حافظهٔ آهنگ‌ها و اسناد دانشی را ایندکس کن:

```powershell
python manage.py index_music_memory --all-songs --knowledge
```

برای بازسازی اجباری تمام بردارها (مثلاً پس از تغییر مدل Embedding) از این دستور استفاده کن:

```powershell
python manage.py index_music_memory --all-songs --knowledge --force
```

۷. برای بازتنظیم سطح حافظهٔ آهنگ‌ها:

```powershell
python manage.py rebalance_music_memory
```

برای بازسازی پروفایل سلیقهٔ یک کاربر:

```powershell
python manage.py rebuild_music_profile USERNAME
```

## ۳. تنظیمات پیشنهادی

```python
MUSIC_MEMORY_EMBEDDING_MODEL = (
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
)
MUSIC_MEMORY_EMBEDDING_DEVICE = "cpu"  # در صورت نیاز: "cuda"
MUSIC_MEMORY_EMBEDDING_BATCH_SIZE = 32
MUSIC_MEMORY_EMBEDDING_MAX_SEQ_LENGTH = 256
MUSIC_MEMORY_MAX_EMBEDDING_CHARS = 12000

MUSIC_MEMORY_INDEX_BATCH_SIZE = 32
MUSIC_MEMORY_DB_BATCH_SIZE = 200
MUSIC_MEMORY_CHUNK_SIZE = 850
MUSIC_MEMORY_CHUNK_OVERLAP = 120

MUSIC_MEMORY_MIN_SIMILARITY = 0.20
MUSIC_MEMORY_KNOWLEDGE_MIN_SIMILARITY = 0.18
MUSIC_MEMORY_MAX_RETRIEVAL_CANDIDATES = 5000
MUSIC_MEMORY_MAX_KNOWLEDGE_CANDIDATES = 3000
MUSIC_MEMORY_RRF_K = 60
MUSIC_MEMORY_RECOMMENDATION_MAX_CANDIDATES = 3000
MUSIC_MEMORY_MIN_RECOMMENDATION_COVERAGE = 0.35

MUSIC_MEMORY_HISTORY_MESSAGES = 8
MUSIC_MEMORY_HISTORY_MESSAGE_CHARS = 1600
MUSIC_MEMORY_MAX_QUERY_CHARS = 2500
MUSIC_MEMORY_LLM_MAX_MESSAGE_CHARS = 12000

MUSIC_MEMORY_LLM_CLIENT = "shop_memory.services.llm_client.LLMClient"
MUSIC_MEMORY_SONG_DETAIL_URL = "music:song_detail"
MUSIC_MEMORY_SONG_DETAIL_FALLBACK = "/music/song/{slug}/"
```

`MUSIC_MEMORY_EMBEDDING_DEVICE` را فقط در صورتی روی `cuda` بگذار که PyTorch نصب‌شده در محیط پروژه واقعاً CUDA را پشتیبانی کند.

## ۴. نکات مهم پس از جایگزینی

- Retriever جدید، فقط حافظه‌هایی را بازیابی می‌کند که `embedding_model` آن‌ها با مدل فعال فعلی برابر باشد. اگر مدل عوض شده یا مقدار قدیمی خالی است، باید Indexing را اجرا کنی.
- جستجوی ترکیبی شامل Dense Retrieval و یک جستجوی واژه‌ای سبک مبتنی بر فیلدهای متنی است. مسیر واژه‌ای با تطبیق عبارت/توکن روی کاندیدهای محدود انجام می‌شود و **BM25 کامل نیست**.
- RRF رتبهٔ نتایج Dense و واژه‌ای را ادغام می‌کند. `retrieval_score` الزاماً Cosine Similarity نیست؛ چون ممکن است نتیجه فقط از مسیر واژه‌ای آمده باشد.
- Embeddingها هنوز در `JSONField` ذخیره می‌شوند. این راه‌حل برای کاتالوگ کوچک تا متوسط مناسب است. برای کاتالوگ بسیار بزرگ، pgvector یا یک Vector Database مناسب‌تر خواهد بود.
- پیشنهاد آهنگ قاعده‌محور و مبتنی بر متادیتا، پروفایل و تعامل‌هاست؛ تشخیص شخصیت روان‌شناختی انجام نمی‌دهد.
- بازسازی پروفایل از پخش‌های حداقل ۳۰ ثانیه و علاقه‌مندی‌های ثبت‌شده استفاده می‌کند. زمان شنیدن واقعی باید از Player به `MusicInteraction.listened_seconds` ارسال شود تا این بخش دقیق عمل کند.
- گفت‌وگوی ناشناس بدون `session_key` معتبر پذیرفته نمی‌شود تا مکالمه‌های مهمان بین کاربران مخلوط نشوند.
- Human Handoff فقط درخواست را ثبت و وضعیت آن را مدیریت می‌کند؛ اعلان ایمیل، پنل کارشناس یا سیستم Ticketing در این پوشه پیاده‌سازی نشده است.

## ۵. تست و عیب‌یابی

اگر پس از جایگزینی خطای Import دریافت کردی، نسخهٔ فعلی `music_memory/models.py` و `music/models_extra.py` را با قرارداد مدل‌های بالا مقایسه کن.

اگر نتایج بازیابی صفر شد:

1. وضعیت `MusicSongMemory.index_status` را بررسی کن.
2. مقدار `embedding_model` را با `MUSIC_MEMORY_EMBEDDING_MODEL` مقایسه کن.
3. مطمئن شو آهنگ‌ها `published` هستند.
4. دستور `index_music_memory --all-songs --knowledge` را اجرا کن.
5. اگر مدل یا فرمت بردار تغییر کرده، از `--force` استفاده کن.

این بسته به‌تنهایی Migration جدیدی لازم ندارد؛ فیلد جدیدی به مدل‌ها اضافه نشده است.

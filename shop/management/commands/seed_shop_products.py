import csv
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from shop.models import Category, Product
from shop_memory.manager import ShopMemoryManager
from shop_memory.signals import suspend_product_memory_sync

JSON_FIELDS = {
    "tags",
    "music_genres",
    "target_audience",
    "specifications",
    "feature_vector",
    "ai_keywords",
    "ai_extracted_attributes",
    "ai_price_analysis",
    "ai_embedding",
}
DECIMAL_FIELDS = {
    "price",
    "sale_price",
    "cost_price",
    "average_rating",
    "popularity_score",
}
INTEGER_FIELDS = {
    "release_year",
    "stock_quantity",
    "low_stock_threshold",
    "view_count",
    "wishlist_count",
    "cart_add_count",
    "purchase_count",
    "rating_count",
}
BOOLEAN_FIELDS = {"allow_backorder"}
REQUIRED_COLUMNS = {
    "sku", "slug", "name", "product_type", "category_slug",
    "category_name", "category_description", "status", "price",
    "currency_code", "authenticity", "tags", "music_genres",
    "target_audience", "specifications",
}
PRODUCT_FIELDS = [
    "slug", "name", "product_type", "status", "artist_name",
    "album_name", "collection_name", "authenticity", "edition",
    "release_year", "short_description", "description", "tags",
    "music_genres", "target_audience", "specifications", "currency_code",
    "price", "sale_price", "cost_price", "stock_quantity",
    "low_stock_threshold", "allow_backorder", "view_count",
    "wishlist_count", "cart_add_count", "purchase_count", "average_rating",
    "rating_count", "popularity_score", "price_segment", "feature_vector",
    "cluster_label", "ai_summary", "ai_search_text", "ai_keywords",
    "ai_extracted_attributes", "ai_price_analysis", "ai_embedding",
    "ai_status", "ai_model_name", "embedding_model", "ai_processed_at",
]


def parse_value(field, raw, line_number):
    raw = "" if raw is None else raw.strip()
    if field in JSON_FIELDS:
        if not raw:
            return {} if field in {"specifications", "feature_vector", "ai_extracted_attributes", "ai_price_analysis"} else []
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise CommandError(f"ردیف {line_number}: مقدار JSON فیلد {field} معتبر نیست: {exc}")
    if field in DECIMAL_FIELDS:
        if not raw:
            return None if field in {"sale_price", "cost_price"} else Decimal("0")
        try:
            return Decimal(raw)
        except InvalidOperation:
            raise CommandError(f"ردیف {line_number}: مقدار عددی فیلد {field} معتبر نیست.")
    if field in INTEGER_FIELDS:
        return int(raw) if raw else None
    if field in BOOLEAN_FIELDS:
        return raw.lower() in {"1", "true", "yes", "بله"}
    if field == "ai_processed_at":
        # All generated rows are pending, so this should remain None.
        return None
    return raw


class Command(BaseCommand):
    help = "Import the 3,000 synthetic PhygaPlanet shop products from CSV."

    def add_arguments(self, parser):
        parser.add_argument("--file", required=True, help="Path to shop_products_3000.csv")
        parser.add_argument("--limit", type=int, default=None, help="Import only the first N rows (useful for a trial run).")
        parser.add_argument("--dry-run", action="store_true", help="Validate the CSV without writing to the database.")

    def handle(self, *args, **options):
        csv_path = Path(options["file"]).expanduser()
        if not csv_path.is_file():
            raise CommandError(f"فایل پیدا نشد: {csv_path}")

        created = updated = 0
        seen_skus = set()
        changed_product_ids = []

        try:
            handle = csv_path.open("r", encoding="utf-8-sig", newline="")
        except OSError as exc:
            raise CommandError(f"امکان خواندن فایل وجود ندارد: {exc}")

        with handle:
            reader = csv.DictReader(handle)
            missing = REQUIRED_COLUMNS - set(reader.fieldnames or [])
            if missing:
                raise CommandError("ستون‌های ضروری در CSV وجود ندارند: " + ", ".join(sorted(missing)))

            rows = list(reader)
            if options["limit"] is not None:
                rows = rows[:max(0, options["limit"])]
            if not rows:
                raise CommandError("هیچ ردیفی برای ورود پیدا نشد.")

        with suspend_product_memory_sync():
                for line_number, row in enumerate(rows, start=2):
                    sku = (row.get("sku") or "").strip()
                    if not sku:
                        raise CommandError(f"ردیف {line_number}: SKU خالی است.")
                    if sku in seen_skus:
                        raise CommandError(f"ردیف {line_number}: SKU تکراری در فایل: {sku}")
                    seen_skus.add(sku)
    
                    if row.get("product_type") not in {
                        "album", "poster", "mug", "tshirt", "hoodie", "keychain",
                        "sticker", "vinyl", "tote_bag", "collectible", "other",
                    }:
                        raise CommandError(f"ردیف {line_number}: product_type نامعتبر است.")
                    if row.get("status") not in {"draft", "published", "archived"}:
                        raise CommandError(f"ردیف {line_number}: status نامعتبر است.")
    
                    category_name = (row.get("category_name") or "").strip()
                    category_slug = (row.get("category_slug") or "").strip()
                    if not category_name or not category_slug:
                        raise CommandError(f"ردیف {line_number}: مشخصات دسته‌بندی ناقص است.")
    
                    defaults = {}
                    for field in PRODUCT_FIELDS:
                        defaults[field] = parse_value(field, row.get(field), line_number)
                    defaults["created_by"] = None
    
                    price = defaults["price"]
                    sale_price = defaults["sale_price"]
                    if price is None or price < 0:
                        raise CommandError(f"ردیف {line_number}: قیمت پایه معتبر نیست.")
                    if sale_price is not None and sale_price >= price:
                        raise CommandError(f"ردیف {line_number}: sale_price باید از price کمتر باشد.")
    
                    if options["dry_run"]:
                        continue
    
                    try:
                        with transaction.atomic():
                            category, _ = Category.objects.get_or_create(
                                name=category_name,
                                defaults={
                                    "slug": category_slug,
                                    "description": row.get("category_description", ""),
                                    "is_active": True,
                                },
                            )
                            if not category.is_active:
                                category.is_active = True
                                category.save(update_fields=["is_active"])
                            defaults["category"] = category
                            product, was_created = Product.objects.update_or_create(
                                sku=sku,
                                defaults=defaults,
                            )
                            changed_product_ids.append(product.pk)
                            if was_created:
                                created += 1
                            else:
                                updated += 1
                    except Exception as exc:
                        raise CommandError(f"خطا هنگام ورود ردیف {line_number} با SKU={sku}: {exc}") from exc

        if options["dry_run"]:
            self.stdout.write(self.style.SUCCESS(
                f"اعتبارسنجی موفق بود: {len(rows)} ردیف بررسی شد؛ هیچ داده‌ای در دیتابیس ذخیره نشد."
            ))
        else:
            sync_result = ShopMemoryManager.sync_products(changed_product_ids)
            self.stdout.write(self.style.SUCCESS(
                f"ورود داده تمام شد. ایجاد جدید: {created} | به‌روزرسانی: {updated} | مجموع بررسی‌شده: {len(rows)}"
            ))
            self.stdout.write(
                "اجرای مجدد همین دستور بر اساس SKU داده تکراری نمی‌سازد؛ رکوردهای آزمایشی موجود را به‌روزرسانی می‌کند."
            )
            self.stdout.write(
                f"همگام‌سازی حافظه محصول: موفق {sync_result['synced']} | ناموفق {sync_result['failed']}"
            )
            if sync_result["failed"]:
                for item in sync_result["errors"][:10]:
                    self.stderr.write(
                        f"Product {item['product_id']}: {item['error']}"
                    )
                raise CommandError(
                    "CSV import completed, but some product memories could not be synchronized. "
                    "Fix the listed records and run the import again to update them."
                )

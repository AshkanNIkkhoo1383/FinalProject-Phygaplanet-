"""Safely integrate the PhygaPlanet shop data-mining starter patch.

Run from the Django project root:
    python path/to/apply_phyga_patch.py --dry-run
    python path/to/apply_phyga_patch.py

The script checks every expected anchor before writing anything and saves
backups under .phyga_patch_backup/.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[1]


class PatchError(RuntimeError):
    pass


def require_once(text: str, old: str, label: str) -> None:
    count = text.count(old)
    if count != 1:
        raise PatchError(f"{label}: expected exactly one matching block, found {count}.")


def replace_once(text: str, old: str, new: str, label: str) -> str:
    require_once(text, old, label)
    return text.replace(old, new, 1)


def _remove_top_level_block(text: str, class_name: str, start_field: str, next_section: str) -> str:
    """Remove a field block accidentally declared at module scope."""
    class_pos = text.find(class_name)
    if class_pos < 0:
        raise PatchError(f"shop_memory/models.py: class {class_name} not found")
    start = text.find(start_field, class_pos)
    if start < 0:
        return text  # already fixed or source version differs in this area
    line_start = text.rfind("\n", 0, start) + 1
    indentation = text[line_start:start]
    if indentation:
        # A correctly declared model field has four leading spaces.
        return text
    end = text.find(next_section, start)
    if end < 0:
        raise PatchError(f"shop_memory/models.py: end marker after {class_name} not found")
    return text[:start] + text[end:]


def _insert_fields(text: str, class_name: str, before: str, fields: str, first_field: str) -> str:
    class_pos = text.find(class_name)
    if class_pos < 0:
        raise PatchError(f"shop_memory/models.py: class {class_name} not found")
    next_class = text.find("\nclass ", class_pos + len(class_name))
    if next_class < 0:
        next_class = len(text)
    class_text = text[class_pos:next_class]
    if first_field in class_text:
        return text  # already fixed
    marker_pos = text.find(before, class_pos, next_class)
    if marker_pos < 0:
        raise PatchError(f"shop_memory/models.py: insertion marker for {class_name} not found")
    return text[:marker_pos] + fields + text[marker_pos:]


def patch_shop_memory_models(text: str) -> str:
    # Remove the module-level declarations from the three affected classes.
    text = _remove_top_level_block(
        text,
        "class KnowledgeDocument(models.Model):",
        "admin_importance = models.PositiveSmallIntegerField(",
        "# =====================================================\n# 3. Knowledge Chunk",
    )
    text = _remove_top_level_block(
        text,
        "class KnowledgeChunk(models.Model):",
        "access_count = models.PositiveBigIntegerField(",
        "# =====================================================\n# 4. Requested Product",
    )
    text = _remove_top_level_block(
        text,
        "class RequestedProduct(models.Model):",
        "admin_importance = models.PositiveSmallIntegerField(",
        "# =====================================================\n# 5. Product Request Event",
    )

    document_fields = '''    # Memory lifecycle fields used by ShopMemoryManager.\n    admin_importance = models.PositiveSmallIntegerField(\n        default=3,\n        validators=[MinValueValidator(1), MaxValueValidator(5)],\n    )\n    access_count = models.PositiveBigIntegerField(default=0)\n    last_accessed_at = models.DateTimeField(null=True, blank=True)\n    importance_score = models.PositiveSmallIntegerField(\n        default=0,\n        validators=[MinValueValidator(0), MaxValueValidator(100)],\n    )\n    memory_level = models.CharField(\n        max_length=20, choices=MEMORY_LEVELS, default="normal"\n    )\n    is_protected = models.BooleanField(default=True)\n\n'''
    text = _insert_fields(
        text,
        "class KnowledgeDocument(models.Model):",
        "    def get_rag_text(self):",
        document_fields,
        "    admin_importance = models.PositiveSmallIntegerField(",
    )

    chunk_fields = '''    # Access statistics are tracked per retrieved chunk.\n    access_count = models.PositiveBigIntegerField(default=0)\n    last_accessed_at = models.DateTimeField(null=True, blank=True)\n\n'''
    text = _insert_fields(
        text,
        "class KnowledgeChunk(models.Model):",
        "    def __str__(self):",
        chunk_fields,
        "    access_count = models.PositiveBigIntegerField(",
    )

    request_fields = '''    # Admin priority and protection are used by demand classification.\n    admin_importance = models.PositiveSmallIntegerField(\n        default=3,\n        validators=[MinValueValidator(1), MaxValueValidator(5)],\n    )\n    is_protected = models.BooleanField(default=False)\n\n'''
    text = _insert_fields(
        text,
        "class RequestedProduct(models.Model):",
        "    def update_demand_level(self):",
        request_fields,
        "    admin_importance = models.PositiveSmallIntegerField(",
    )
    return text


def build_changes(project_root: Path) -> dict[Path, str]:
    files = {
        "memory_models": project_root / "shop_memory" / "models.py",
        "shop_models": project_root / "shop" / "models.py",
        "interactions": project_root / "shop" / "services" / "interactions.py",
        "views": project_root / "shop" / "views.py",
        "home_template": project_root / "shop" / "templates" / "shop_ui" / "home.html",
        "detail_template": project_root / "shop" / "templates" / "shop_ui" / "product_detail.html",
    }
    missing = [str(path.relative_to(project_root)) for path in files.values() if not path.is_file()]
    if missing:
        raise PatchError("Required project files not found: " + ", ".join(missing))

    content = {key: path.read_text(encoding="utf-8") for key, path in files.items()}

    # 1) Repair misplaced Shop Memory fields.
    content["memory_models"] = patch_shop_memory_models(content["memory_models"])

    # 2) Log recommendation/product-card impressions.
    old_choices = '''INTERACTION_TYPES = [\n    ("view", "View"),\n    ("click", "Click"),\n    ("wishlist", "Wishlist"),\n    ("cart", "Add to Cart"),\n    ("purchase", "Purchase"),\n    ("compare", "Compare"),\n    ("share", "Share"),\n]'''
    new_choices = '''INTERACTION_TYPES = [\n    ("impression", "Product Impression"),\n    ("view", "View"),\n    ("click", "Click"),\n    ("wishlist", "Wishlist"),\n    ("cart", "Add to Cart"),\n    ("purchase", "Purchase"),\n    ("compare", "Compare"),\n    ("share", "Share"),\n]'''
    content["shop_models"] = replace_once(content["shop_models"], old_choices, new_choices, "shop/models.py interaction choices")

    interaction_signature = '''    quantity: int = 1,\n    search_query: str = "",\n    metadata=None,\n):'''
    interaction_signature_new = '''    quantity: int = 1,\n    search_query: str = "",\n    dwell_time_seconds: int = 0,\n    metadata=None,\n):'''
    content["interactions"] = replace_once(
        content["interactions"], interaction_signature, interaction_signature_new,
        "shop/services/interactions.py function signature",
    )
    validation_marker = '''    if source not in allowed_sources:\n        source = \"direct\"\n\n    user = request.user if getattr(request, \"user\", None) and request.user.is_authenticated else None'''
    validation_replacement = '''    if source not in allowed_sources:\n        source = \"direct\"\n\n    try:\n        dwell_time_seconds = max(0, min(3600, int(dwell_time_seconds or 0)))\n    except (TypeError, ValueError, OverflowError):\n        dwell_time_seconds = 0\n\n    user = request.user if getattr(request, \"user\", None) and request.user.is_authenticated else None'''
    content["interactions"] = replace_once(
        content["interactions"], validation_marker, validation_replacement,
        "shop/services/interactions.py dwell-time validation",
    )
    quantity_marker = '''        quantity=max(1, int(quantity or 1)),\n        price_at_event=product.current_price,'''
    quantity_replacement = '''        quantity=max(1, int(quantity or 1)),\n        dwell_time_seconds=dwell_time_seconds,\n        price_at_event=product.current_price,'''
    content["interactions"] = replace_once(
        content["interactions"], quantity_marker, quantity_replacement,
        "shop/services/interactions.py dwell-time field",
    )

    # 3) Integrate recommendations into the existing shop views without
    # replacing the user's entire views.py file.
    interaction_import = "from .services.interactions import record_product_interaction\n"
    recommendation_import = (
        interaction_import
        + "from .services.recommendations import (\n"
        + "    get_content_recommendations,\n"
        + "    get_frequently_bought_together,\n"
        + "    get_personalized_recommendations,\n"
        + ")\n"
    )
    content["views"] = replace_once(
        content["views"], interaction_import, recommendation_import,
        "shop/views.py recommendation imports",
    )

    old_related = '''    related_qs = (\n        published_products()\n        .filter(Q(category=product.category) | Q(product_type=product.product_type))\n        .exclude(pk=product.pk)\n        .order_by("-popularity_score", "-purchase_count", "-created_at")\n        .distinct()[:4]\n    )'''
    new_related = '''    related_qs = get_content_recommendations(product, limit=4)\n    frequently_bought_qs = get_frequently_bought_together(product, limit=4)'''
    content["views"] = replace_once(content["views"], old_related, new_related, "shop/views.py related products")

    # Record the impressions of recommendation cards on product detail pages.
    content["views"] = replace_once(
        content["views"],
        "def _detail_context(product, *, review_form=None):",
        "def _detail_context(product, *, review_form=None, request=None):",
        "shop/views.py detail context signature",
    )
    detail_impression_marker = '''    frequently_bought_qs = get_frequently_bought_together(product, limit=4)\n    reviews = ('''
    detail_impression_replacement = '''    frequently_bought_qs = get_frequently_bought_together(product, limit=4)
    if request is not None:
        for placement, items in (("detail_related", related_qs), ("frequently_bought", frequently_bought_qs)):
            for position, item in enumerate(items, start=1):
                record_product_interaction(
                    request, item, event_type="impression", source="recommendation",
                    metadata={"placement": placement, "position": position, "algorithm": "content_or_association_v1"},
                )
    reviews = ('''
    content["views"] = replace_once(
        content["views"], detail_impression_marker, detail_impression_replacement,
        "shop/views.py detail recommendation impressions",
    )

    related_context = '''        "related_products": [product_to_ui(item, source="recommendation") for item in related_qs],\n        "reviews": reviews,'''
    related_context_new = '''        "related_products": [product_to_ui(item, source="recommendation") for item in related_qs],\n        "frequently_bought_products": [\n            product_to_ui(item, source="recommendation") for item in frequently_bought_qs\n        ],\n        "reviews": reviews,'''
    content["views"] = replace_once(
        content["views"], related_context, related_context_new,
        "shop/views.py recommendation context",
    )
    content["views"] = replace_once(
        content["views"],
        "return render(request, \"shop_ui/product_detail.html\", _detail_context(product))",
        "return render(request, \"shop_ui/product_detail.html\", _detail_context(product, request=request))",
        "shop/views.py product detail context call",
    )
    content["views"] = replace_once(
        content["views"],
        "context = _detail_context(product, review_form=form)",
        "context = _detail_context(product, review_form=form, request=request)",
        "shop/views.py review-error context call",
    )

    old_home = '''@require_GET\ndef shop_home(request):\n    """Shop landing page. Mike's picks are currently popularity-based, not LLM output."""\n    base = published_products()\n    featured = base.order_by("-popularity_score", "-purchase_count", "-view_count", "-created_at")[:4]\n    newest = base.order_by("-created_at")[:4]\n    return render(request, "shop_ui/home.html", {\n        "featured_products": [product_to_ui(item, featured=True, source="recommendation") for item in featured],\n        "new_products": [product_to_ui(item, source="category") for item in newest],\n    })'''
    new_home = '''@require_GET\ndef shop_home(request):\n    """Show a user's behavior-based recommendations, with a popular fallback."""\n    base = published_products()\n    user = request.user if request.user.is_authenticated else None\n    featured = get_personalized_recommendations(user, limit=4)\n    has_profile = bool(featured and getattr(featured[0], "recommendation_mode", "") == "personalized")\n    newest = list(base.order_by("-created_at")[:4])\n\n    # Store what was actually shown. These events are not used as preference\n    # signals; they make later CTR/evaluation possible.\n    for position, item in enumerate(featured, start=1):\n        record_product_interaction(\n            request, item, event_type="impression", source="recommendation",\n            metadata={"placement": "home_featured", "position": position, "algorithm": "hybrid_v1"},\n        )\n\n    return render(request, "shop_ui/home.html", {\n        "featured_products": [product_to_ui(item, featured=True, source="recommendation") for item in featured],\n        "new_products": [product_to_ui(item, source="category") for item in newest],\n        "show_personalized_recommendations": has_profile,\n    })'''
    content["views"] = replace_once(content["views"], old_home, new_home, "shop/views.py shop_home")

    list_marker = '''    products = [product_to_ui(item, source=list_source) for item in page_obj.object_list]\n    query_params = request.GET.copy()'''
    list_replacement = '''    products = [product_to_ui(item, source=list_source) for item in page_obj.object_list]\n    for position, item in enumerate(page_obj.object_list, start=1):\n        record_product_interaction(\n            request, item, event_type="impression", source=list_source,\n            search_query=query,\n            metadata={"placement": "product_list", "position": position, "sort": sort},\n        )\n    query_params = request.GET.copy()'''
    content["views"] = replace_once(content["views"], list_marker, list_replacement, "shop/views.py product-list impressions")

    # 4) Update existing headings and render association-rule results on the
    # product detail page. Existing card markup and styling are reused.
    old_heading = '''<span class="section-kicker">MIKE'S SMALL SELECTION</span><h2>پیشنهادهای <em>مایک</em></h2><p class="section-subtitle">چند انتخاب جذاب، به‌جای صدها گزینه تکراری.</p>'''
    new_heading = '''<span class="section-kicker">{% if show_personalized_recommendations %}MADE FOR YOU{% else %}MIKE'S SMALL SELECTION{% endif %}</span><h2>{% if show_personalized_recommendations %}پیشنهادهایی <em>برای تو</em>{% else %}پیشنهادهای <em>مایک</em>{% endif %}</h2><p class="section-subtitle">{% if show_personalized_recommendations %}بر اساس محصولاتی که دیده‌ای و به آن‌ها علاقه نشان داده‌ای.{% else %}چند انتخاب جذاب، به‌جای صدها گزینه تکراری.{% endif %}</p>'''
    content["home_template"] = replace_once(content["home_template"], old_heading, new_heading, "home template recommendation heading")

    association_section = '''\n{% if frequently_bought_products %}\n<section class="related-section frequently-bought-section"><div class="container section-block"><div class="section-heading"><div><span class="section-kicker">SHOPPING PATTERNS</span><h2>خریداران این کالا، <em>این‌ها را هم خریده‌اند.</em></h2><p class="section-subtitle">این پیشنهادها از سفارش‌های پرداخت‌شده فروشگاه استخراج شده‌اند.</p></div></div><div class="product-grid">{% for product in frequently_bought_products %}{% include 'shop_ui/partials/product_card.html' with product=product %}{% endfor %}</div></div></section>\n{% endif %}\n'''
    detail_end = "{% endblock %}"
    detail_text = content["detail_template"]
    detail_end_pos = detail_text.rfind(detail_end)
    if detail_end_pos < 0:
        raise PatchError("product_detail.html: no {% endblock %} marker found")
    # product_detail.html may contain nested/overridable blocks (for example
    # detail_home_url and detail_shop_url). Insert before the LAST marker,
    # which closes the outer content block, rather than requiring it to be
    # the only endblock in the whole template.
    trailing_text = detail_text[detail_end_pos + len(detail_end):]
    if trailing_text.strip():
        raise PatchError("product_detail.html: final {% endblock %} is not the last non-whitespace content")
    content_block_pos = detail_text.rfind("{% block content %}", 0, detail_end_pos)
    if content_block_pos < 0:
        raise PatchError("product_detail.html: outer {% block content %} marker not found")
    content["detail_template"] = (
        detail_text[:detail_end_pos] + association_section + detail_text[detail_end_pos:]
    )

    changes = {files["memory_models"]: content["memory_models"]}
    changes.update({
        files["shop_models"]: content["shop_models"],
        files["interactions"]: content["interactions"],
        files["views"]: content["views"],
        files["home_template"]: content["home_template"],
        files["detail_template"]: content["detail_template"],
    })
    return changes


def main() -> int:
    parser = argparse.ArgumentParser(description="Integrate PhygaPlanet data-mining starter features.")
    parser.add_argument("--dry-run", action="store_true", help="Check the patch without changing project files.")
    args = parser.parse_args()

    project_root = Path.cwd()
    if not (project_root / "manage.py").is_file():
        print("ERROR: Run this script from the folder that contains manage.py.", file=sys.stderr)
        return 2

    service_source = PACKAGE_ROOT / "shop" / "services" / "recommendations.py"
    service_target = project_root / "shop" / "services" / "recommendations.py"
    if not service_source.is_file():
        print("ERROR: package service file is missing.", file=sys.stderr)
        return 2

    additions = [
        (service_source, service_target),
        (PACKAGE_ROOT / "shop" / "test_recommendations.py", project_root / "shop" / "test_recommendations.py"),
        (PACKAGE_ROOT / "shop_memory" / "test_model_repairs.py", project_root / "shop_memory" / "test_model_repairs.py"),
    ]

    try:
        changes = build_changes(project_root)
        addition_states = []
        for source_path, target_path in additions:
            if not source_path.is_file():
                raise PatchError(f"Package file missing: {source_path.relative_to(PACKAGE_ROOT)}")
            same = target_path.is_file() and target_path.read_text(encoding="utf-8") == source_path.read_text(encoding="utf-8")
            if target_path.exists() and not same:
                raise PatchError(f"{target_path.relative_to(project_root)} already exists and differs. Back it up and merge manually before running this patch.")
            addition_states.append((source_path, target_path, same))
    except (PatchError, OSError) as exc:
        print(f"PATCH ABORTED: {exc}", file=sys.stderr)
        print("No project files have been changed.", file=sys.stderr)
        return 1

    print("Files ready to update:")
    for path in changes:
        print(" -", path.relative_to(project_root))
    for _source_path, target_path, same in addition_states:
        status = "already installed" if same else "new file"
        print(f" - {target_path.relative_to(project_root)} ({status})")

    if args.dry_run:
        print("\nDry run passed. No files were changed.")
        return 0

    backup_root = project_root / ".phyga_patch_backup"
    for path, new_text in changes.items():
        relative = path.relative_to(project_root)
        backup_path = backup_root / relative
        backup_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, backup_path)
        path.write_text(new_text, encoding="utf-8", newline="")

    for source_path, target_path, same in addition_states:
        if same:
            continue
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(source_path.read_text(encoding="utf-8"), encoding="utf-8", newline="")

    print("\nPatch applied successfully.")
    print("Backups saved under .phyga_patch_backup/")
    print("Next: python manage.py makemigrations shop shop_memory && python manage.py migrate")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

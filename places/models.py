from django.db import models
from django.db.models import Q
from django.urls import reverse

from . import aura
from .prefectures import PREF_SLUGS


class Prefecture(models.Model):
    code = models.CharField("都道府県コード", max_length=2, unique=True)
    name = models.CharField("名前", max_length=10, unique=True)
    ijuu_portal_url = models.URLField("県の移住ポータル", blank=True)

    class Meta:
        ordering = ["code"]
        verbose_name = verbose_name_plural = "都道府県"

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("places:prefecture_detail", args=[PREF_SLUGS[self.code]])


class Municipality(models.Model):
    code = models.CharField("市区町村コード（5桁）", max_length=5, unique=True)
    prefecture = models.ForeignKey(Prefecture, on_delete=models.PROTECT, related_name="municipalities")
    name = models.CharField("正式名（都道府県名つき）", max_length=40)
    short_name = models.CharField("市区町村名", max_length=30, db_index=True)
    lat = models.FloatField("緯度", null=True, blank=True)
    lng = models.FloatField("経度", null=True, blank=True)
    point_source = models.CharField("座標の出典", max_length=20, blank=True)

    official_site_url = models.URLField("自治体の公式サイト", blank=True)
    official_ijuu_url = models.URLField("移住ページ（自治体公式）", blank=True)
    consultation_url = models.URLField("移住相談窓口", blank=True)
    akiya_bank_url = models.URLField("空き家バンク", blank=True)
    trial_stay_url = models.URLField("お試し移住", blank=True)
    intro = models.TextField("紹介文", blank=True)
    aura_slug = models.CharField("AURA の slug", max_length=80, blank=True)

    class Meta:
        ordering = ["code"]
        verbose_name = verbose_name_plural = "市区町村"

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("places:municipality_detail", args=[self.code])

    @property
    def aura_path(self):
        """AURA（姉妹サイト）の同じ自治体のページ。URL にするときは {% aura_link %} か aura.link() を使う。"""
        return f"/area/{self.aura_slug}/" if self.aura_slug else ""

    @property
    def aura_lead(self):
        """AURA の物語の書き出しの一文。"""
        return aura.lead(self.code) if self.aura_slug else ""

    def applicable_programs(self):
        """この自治体へ移住する人に関わる制度（国・県・市町村）。受付が終わったものは最後に並ぶ。"""
        return (
            SupportProgram.objects.published()
            .filter(
                Q(scope=SupportProgram.Scope.NATIONAL)
                | Q(scope=SupportProgram.Scope.PREFECTURE, prefecture_id=self.prefecture_id)
                | Q(scope=SupportProgram.Scope.MUNICIPALITY, municipality=self)
            )
            .closed_last()
            .prefetch_related("targets")
        )


class Target(models.Model):
    """制度の対象（子育て世帯、テレワーク、起業 など）。検索の絞り込みに使う。"""

    slug = models.SlugField(unique=True)
    label = models.CharField(max_length=30)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "slug"]
        verbose_name = verbose_name_plural = "対象"

    def __str__(self):
        return self.label


class SupportProgramQuerySet(models.QuerySet):
    def published(self):
        return self.filter(is_published=True)

    def not_closed(self):
        """件数や上限額に数える制度（公開中で、受付終了を確認していないもの）。"""
        return self.published().filter(closed_on__isnull=True)

    def closed_last(self):
        """受付が終わった制度を、並びの最後へ回す。"""
        is_closed = models.ExpressionWrapper(Q(closed_on__isnull=False), output_field=models.BooleanField())
        return self.annotate(is_closed=is_closed).order_by("is_closed", *self.model._meta.ordering)


class SupportProgram(models.Model):
    class Scope(models.TextChoices):
        NATIONAL = "national", "国"
        PREFECTURE = "prefecture", "都道府県"
        MUNICIPALITY = "municipality", "市区町村"

    class Category(models.TextChoices):
        MOVING = "moving", "移住支援金"
        HOUSING = "housing", "住まい（家賃・購入・改修）"
        CHILDCARE = "childcare", "子育て"
        WORK = "work", "仕事・就業・起業"
        TRIAL = "trial", "お試し移住・体験"
        OTHER = "other", "その他"

    key = models.SlugField(
        "取り込みキー", max_length=80, unique=True, null=True, blank=True,
        help_text="JSON から取り込んだ制度の識別子。管理画面で手入力した制度は空でよい",
    )
    scope = models.CharField("実施主体", max_length=12, choices=Scope.choices)
    prefecture = models.ForeignKey(
        Prefecture, on_delete=models.CASCADE, null=True, blank=True, related_name="programs"
    )
    municipality = models.ForeignKey(
        Municipality, on_delete=models.CASCADE, null=True, blank=True, related_name="programs"
    )
    category = models.CharField("分類", max_length=12, choices=Category.choices)
    title = models.CharField("制度名", max_length=120)
    summary = models.TextField("概要")
    max_amount_yen = models.PositiveIntegerField("上限額（円）", null=True, blank=True)
    targets = models.ManyToManyField(Target, blank=True, verbose_name="対象")

    source_url = models.URLField("出典URL", max_length=500)
    verified_on = models.DateField("最終確認日", null=True, blank=True)
    valid_until = models.DateField("受付期限", null=True, blank=True)
    closed_on = models.DateField(
        "受付終了を確認した日", null=True, blank=True,
        help_text="入れると「受付終了」の印が付き、件数から外れる。受付が再開したら空に戻す",
    )
    is_published = models.BooleanField("公開", default=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = SupportProgramQuerySet.as_manager()

    class Meta:
        ordering = ["scope", "category", "title"]
        verbose_name = verbose_name_plural = "支援制度"
        constraints = [
            models.CheckConstraint(
                name="program_scope_matches_owner",
                condition=(
                    Q(scope="national", prefecture__isnull=True, municipality__isnull=True)
                    | Q(scope="prefecture", prefecture__isnull=False, municipality__isnull=True)
                    | Q(scope="municipality", municipality__isnull=False)
                ),
            )
        ]

    def __str__(self):
        return self.title

    @property
    def owner_label(self):
        if self.scope == self.Scope.MUNICIPALITY and self.municipality:
            return self.municipality.name
        if self.scope == self.Scope.PREFECTURE and self.prefecture:
            return self.prefecture.name
        return "国"


class PageHit(models.Model):
    """1日ごとの閲覧数。個人を見分ける情報（IP アドレスや Cookie の値）は持たない。"""

    class Kind(models.TextChoices):
        VIEW = "view", "閲覧"
        AURA = "aura", "AURAへのクリック"

    class Source(models.TextChoices):
        SEARCH = "search", "検索"
        AURA = "aura", "AURA"
        OTHER = "other", "ほかのサイト"
        DIRECT = "direct", "直接・不明"
        INTERNAL = "internal", "サイト内の移動"

    date = models.DateField("日付")
    kind = models.CharField("種類", max_length=5, choices=Kind.choices)
    path = models.CharField("ページ", max_length=100)
    source = models.CharField("どこから", max_length=8, choices=Source.choices)
    count = models.PositiveIntegerField("回数", default=0)

    class Meta:
        verbose_name = verbose_name_plural = "閲覧数"
        constraints = [
            models.UniqueConstraint(fields=["date", "kind", "path", "source"], name="page_hit_unique")
        ]

    def __str__(self):
        return f"{self.date} {self.path} {self.count}"


class SiteEvent(models.Model):
    """閲覧数の前後を比べるための「この日に何をしたか」のメモ。"""

    date = models.DateField("日付")
    label = models.CharField("やったこと", max_length=60)

    class Meta:
        ordering = ["-date", "-id"]
        verbose_name = verbose_name_plural = "施策の記録"

    def __str__(self):
        return f"{self.date} {self.label}"

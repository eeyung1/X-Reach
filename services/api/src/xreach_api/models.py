"""Validated request and response models for the scoring API."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    field_validator,
    model_validator,
)


class Predictions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    favorite: float | None = Field(default=None, ge=0, le=1)
    reply: float | None = Field(default=None, ge=0, le=1)
    retweet: float | None = Field(default=None, ge=0, le=1)
    photo_expand: float | None = Field(default=None, ge=0, le=1)
    video_open: float | None = Field(default=None, ge=0, le=1)
    click: float | None = Field(default=None, ge=0, le=1)
    open_link: float | None = Field(default=None, ge=0, le=1)
    share: float | None = Field(default=None, ge=0, le=1)
    share_via_dm: float | None = Field(default=None, ge=0, le=1)
    share_via_copy_link: float | None = Field(default=None, ge=0, le=1)
    dwell: float | None = Field(default=None, ge=0, le=1)
    quote: float | None = Field(default=None, ge=0, le=1)
    follow_author: float | None = Field(default=None, ge=0, le=1)
    dwell_seconds: float | None = Field(default=None, ge=0, le=86_400)
    click_dwell_seconds: float | None = Field(default=None, ge=0, le=86_400)
    not_interested: float | None = Field(default=None, ge=0, le=1)
    block_author: float | None = Field(default=None, ge=0, le=1)
    mute_author: float | None = Field(default=None, ge=0, le=1)
    report: float | None = Field(default=None, ge=0, le=1)
    not_dwelled: float | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def require_at_least_one_prediction(self) -> Predictions:
        if all(value is None for value in self.model_dump().values()):
            raise ValueError("at least one predicted action head is required")
        return self


SafetyLabel = Literal[
    "spam_high_recall",
    "do_not_amplify",
    "nsfw_high_recall",
    "malicious_url",
]


class CandidateOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    author_id: int = Field(default=0, ge=0, le=18_446_744_073_709_551_615)
    is_reply: bool = False
    is_retweet: bool = False
    is_mutual_follow_author: bool = False
    in_network: bool | None = None
    cold_start_lift_to_rank: int | None = Field(default=None, ge=0)
    visibility_labels: list[SafetyLabel] = Field(default_factory=list)
    has_nsfw_media: bool = False
    has_untrusted_external_url: bool = False
    oon_multiplier: float = Field(default=1.0, ge=0, le=100)


class CandidateInput(CandidateOptions):
    predictions: Predictions


class AnalyzeRequest(CandidateInput):
    text: str = Field(default="", max_length=280)
    media_attached: bool = False

    @model_validator(mode="after")
    def require_draft_content(self) -> AnalyzeRequest:
        if not self.text.strip() and not self.media_attached:
            raise ValueError("text or attached media is required")
        return self


class AutomaticAnalyzeRequest(CandidateOptions):
    text: str = Field(default="", max_length=280)
    media_attached: bool = False

    @model_validator(mode="after")
    def require_draft_content(self) -> AutomaticAnalyzeRequest:
        if not self.text.strip() and not self.media_attached:
            raise ValueError("text or attached media is required")
        return self


class PlacementRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(default="", max_length=280)
    author_id: int = Field(default=0, ge=0, le=18_446_744_073_709_551_615)
    profile_predictions: Predictions
    direct_root_reply_predictions: Predictions
    is_mutual_follow_author: bool = False
    oon_multiplier: float = Field(default=1.0, ge=0, le=100)
    profile_visibility_labels: list[SafetyLabel] = Field(default_factory=list)
    direct_root_reply_visibility_labels: list[SafetyLabel] = Field(default_factory=list)
    profile_has_nsfw_media: bool = False
    direct_root_reply_has_nsfw_media: bool = False
    profile_has_untrusted_external_url: bool = False
    direct_root_reply_has_untrusted_external_url: bool = False


class ScoreOutput(BaseModel):
    weighted_score: float
    final_score: float
    author_diversity_multiplier: float
    out_of_network_multiplier: float
    dropped_by: list[str]


class KeyframeOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str
    timestamp_seconds: float = Field(ge=0)


class MultimodalOutput(BaseModel):
    # Embeddings/features are intentionally omitted from the public API payload.
    model_config = ConfigDict(extra="ignore")

    model_name: str
    embedding_dimension: int = Field(gt=0)
    semantic_id: list[int]
    predictions: Predictions
    modalities: list[str]
    keyframes: list[KeyframeOutput] = Field(default_factory=list)
    video_duration_seconds: float | None = Field(default=None, ge=0)
    quantizer_status: str
    propensity_status: str

    @field_validator("semantic_id", mode="before")
    @classmethod
    def validate_semantic_id(cls, value: object) -> object:
        if (
            not isinstance(value, list)
            or len(value) != 6
            or any(
                not isinstance(code, int)
                or isinstance(code, bool)
                or not 0 <= code < 256
                for code in value
            )
        ):
            raise ValueError("semantic_id must contain six codes from 0 through 255")
        return value


class PercentileBounds(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lower: float = Field(ge=0, le=100)
    upper: float = Field(ge=0, le=100)
    confidence_level: float = Field(gt=0, lt=1)
    method: Literal["dkw"]

    @model_validator(mode="after")
    def require_ordered_bounds(self) -> PercentileBounds:
        if self.lower > self.upper:
            raise ValueError("percentile lower bound cannot exceed upper bound")
        return self


class AnalyzeResponse(BaseModel):
    algorithmic_viability_score: float
    model_score_percentile: float | None = Field(default=None, ge=0, le=100)
    model_score_percentile_bounds: PercentileBounds | None = None
    score_calibration_status: Literal["unavailable", "empirical", "log_normal"] = (
        "unavailable"
    )
    score: ScoreOutput
    placement_recommendation: dict[str, str]
    suggested_tweaks: list[str]
    model_name: str | None = None
    local_topic_codes: list[int] | None = None
    predicted_probabilities: Predictions | None = None
    modalities: list[str] = Field(default_factory=list)
    keyframes: list[KeyframeOutput] = Field(default_factory=list)
    video_duration_seconds: float | None = None
    quantizer_status: str | None = None
    propensity_status: str | None = None
    model_limitations: list[str]


class RadarIngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    events: list[dict[str, object]] = Field(min_length=1, max_length=500)


class AlertRuleConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    min_views_per_minute: float = Field(default=500, ge=0, allow_inf_nan=False)
    max_age_minutes: float = Field(default=30, gt=0, allow_inf_nan=False)
    simclusters: list[str] = Field(default_factory=list, max_length=100)


class AlertWebhookConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    webhook_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    url: str = Field(min_length=1, max_length=2048)
    secret: str = Field(min_length=1, max_length=4096)
    format: Literal["generic", "discord", "slack"] = "generic"

    @field_validator("url")
    @classmethod
    def validate_webhook_url(cls, value: str) -> str:
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("webhook URL must use HTTP or HTTPS and include a host")
        if parsed.username or parsed.password:
            raise ValueError("webhook URL must not contain credentials")
        try:
            parsed.port
        except ValueError as error:
            raise ValueError("webhook URL must include a valid port") from error
        return value


class AlertConfigurationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rules: list[AlertRuleConfig] = Field(max_length=100)
    webhooks: list[AlertWebhookConfig] = Field(max_length=100)

    @model_validator(mode="after")
    def require_unique_ids(self) -> AlertConfigurationRequest:
        if len({rule.rule_id for rule in self.rules}) != len(self.rules):
            raise ValueError("alert rule IDs must be unique")
        if len({target.webhook_id for target in self.webhooks}) != len(self.webhooks):
            raise ValueError("webhook IDs must be unique")
        return self


class AlertConfigurationResponse(BaseModel):
    rules: list[AlertRuleConfig]
    webhooks: list[dict[str, str]]


class AlertTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(min_length=1, max_length=80)
    seed: dict[str, Any]


TelemetryHorizon = Literal["5m", "30m", "2h", "24h", "7d"]
DraftMediaType = Literal["image", "video"]
PublicationSurface = Literal["PROFILE_POST", "DIRECT_ROOT_REPLY"]
OutcomeSource = Literal["platform_api", "archive", "manual"]


class VersionedTelemetryRecord(BaseModel):
    """Common envelope for versioned, validated telemetry records."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    schema_version: Literal["v1"] = "v1"
    recorded_at: AwareDatetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )


class DraftInputRecord(VersionedTelemetryRecord):
    """Draft content and model outputs captured before publication."""

    draft_id: UUID
    text: str = Field(default="", max_length=280)
    media_types: list[DraftMediaType] = Field(default_factory=list, max_length=4)
    content_hash_sha256: str | None = Field(
        default=None, pattern=r"^[0-9a-fA-F]{64}$"
    )
    model_score: float | None = Field(default=None, allow_inf_nan=False)
    model_score_percentile: float | None = Field(
        default=None, ge=0, le=100, allow_inf_nan=False
    )
    local_topic_codes: list[StrictInt] | None = None

    @field_validator("local_topic_codes", mode="before")
    @classmethod
    def validate_local_topic_codes(cls, value: object) -> object:
        if value is None:
            return value
        if isinstance(value, list) and any(isinstance(code, bool) for code in value):
            raise ValueError(
                "local_topic_codes must contain integer codes, not booleans"
            )
        if isinstance(value, list) and len(value) != 6:
            raise ValueError("local_topic_codes must contain six codes from 0 to 255")
        if isinstance(value, list) and any(
            isinstance(code, int) and not 0 <= code < 256 for code in value
        ):
            raise ValueError("local_topic_codes must contain six codes from 0 to 255")
        return value

    @model_validator(mode="after")
    def require_content(self) -> DraftInputRecord:
        if not self.text.strip() and not self.media_types:
            raise ValueError("text or at least one media type is required")
        return self


class AccountContextRecord(VersionedTelemetryRecord):
    """Account attributes observed when a draft is analyzed or published."""

    account_id: str = Field(min_length=1, max_length=64)
    follower_count: StrictInt | None = Field(default=None, ge=0)
    following_count: StrictInt | None = Field(default=None, ge=0)
    post_count: StrictInt | None = Field(default=None, ge=0)
    account_age_days: StrictInt | None = Field(default=None, ge=0)
    verified: bool | None = None


class PublicationContextRecord(VersionedTelemetryRecord):
    """Link a draft to its published post and publication surface."""

    draft_id: UUID
    published_tweet_id: str = Field(min_length=1, max_length=64)
    surface: PublicationSurface
    published_at: AwareDatetime
    conversation_id: str | None = Field(default=None, min_length=1, max_length=64)
    in_reply_to_tweet_id: str | None = Field(
        default=None, min_length=1, max_length=64
    )

    @model_validator(mode="after")
    def require_reply_target(self) -> PublicationContextRecord:
        if self.surface == "DIRECT_ROOT_REPLY" and not self.in_reply_to_tweet_id:
            raise ValueError("direct root replies require in_reply_to_tweet_id")
        if self.surface == "DIRECT_ROOT_REPLY" and not self.conversation_id:
            raise ValueError("direct root replies require conversation_id")
        if (
            self.surface == "DIRECT_ROOT_REPLY"
            and self.in_reply_to_tweet_id != self.conversation_id
        ):
            raise ValueError("direct root replies must target the conversation root")
        return self


class OptimizeTweet(BaseModel):
    """One tweet in a draft thread submitted to the optimizer."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(default="", max_length=280)
    media_attached: bool = False

    @model_validator(mode="after")
    def require_text_or_media(self) -> OptimizeTweet:
        if not self.text.strip() and not self.media_attached:
            raise ValueError("tweet text is required unless media is attached")
        return self


class OptimizeRequest(BaseModel):
    """A draft thread: ordered tweets, hook first, each a self-reply to the prior."""

    model_config = ConfigDict(extra="forbid")

    tweets: list[OptimizeTweet] = Field(min_length=1, max_length=25)

    @model_validator(mode="after")
    def require_thread_content(self) -> OptimizeRequest:
        if not any(
            tweet.text.strip() or tweet.media_attached for tweet in self.tweets
        ):
            raise ValueError("thread must contain text or attached media")
        return self


class OptimizeTweetAnalysis(BaseModel):
    """Per-tweet flow diagnostics from the thread analyzer."""

    index: int
    hook_strength: float
    drop_off_risk: float
    reply_valid: bool
    findings: list[str]


class OptimizeThreadReport(BaseModel):
    """Thread-level pacing, hook and drop-off summary."""

    pacing_score: float
    hook_score: float
    drop_off_risk: float
    overall_score: float
    chain_valid: bool
    tweet_count: int
    tweets: list[OptimizeTweetAnalysis]
    pacing_findings: list[str]
    chain_errors: list[str]


class OptimizeHookAlternative(BaseModel):
    """A ranked rewrite of the opening tweet."""

    rank: int
    strategy: str
    text: str
    score: float


class OptimizeStructuralEdit(BaseModel):
    """A suggested change to the shape of the thread."""

    edit_type: str
    tweet_indices: list[int]
    reason: str
    before: list[str]
    after: str | None


class OptimizeFormatRecommendation(BaseModel):
    """Whether the draft should ship as one post or a self-reply thread."""

    format: Literal["single_post", "thread"]
    reason: str
    single_post_score: float
    thread_score: float
    single_post_text: str


class OptimizeRankedRewrites(BaseModel):
    """Ranked hook alternatives and structural edits for the thread."""

    original_hook: str
    hook_alternatives: list[OptimizeHookAlternative]
    structural_edits: list[OptimizeStructuralEdit]
    ranking_source: Literal["heuristic", "rust_scorer"]
    scorer_error: str | None = None


class OptimizeResponse(BaseModel):
    """Typed optimizer output: thread report, ranked rewrites and format advice."""

    thread_report: OptimizeThreadReport
    ranked_rewrites: OptimizeRankedRewrites
    format_recommendation: OptimizeFormatRecommendation
    model_limitations: list[str]


class OutcomeSnapshotRecord(VersionedTelemetryRecord):
    """Observed cumulative engagement metrics at one supported horizon."""

    draft_id: UUID
    published_tweet_id: str = Field(min_length=1, max_length=64)
    horizon: TelemetryHorizon
    observed_at: AwareDatetime
    source: OutcomeSource = "manual"
    impressions: StrictInt | None = Field(default=None, ge=0)
    likes: StrictInt | None = Field(default=None, ge=0)
    replies: StrictInt | None = Field(default=None, ge=0)
    reposts: StrictInt | None = Field(default=None, ge=0)
    quotes: StrictInt | None = Field(default=None, ge=0)
    bookmarks: StrictInt | None = Field(default=None, ge=0)
    profile_visits: StrictInt | None = Field(default=None, ge=0)
    follows: StrictInt | None = Field(default=None, ge=0)
    video_views: StrictInt | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def require_observed_metric(self) -> OutcomeSnapshotRecord:
        metric_names = (
            "impressions",
            "likes",
            "replies",
            "reposts",
            "quotes",
            "bookmarks",
            "profile_visits",
            "follows",
            "video_views",
        )
        if all(getattr(self, name) is None for name in metric_names):
            raise ValueError("at least one outcome metric must be observed")
        return self

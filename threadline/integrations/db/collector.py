from __future__ import annotations

from threadline.integrations.db.config import DatabaseTelemetryConfig
from threadline.integrations.db.models import (
    DatabaseFingerprintSummary,
    DatabaseInsight,
    DatabaseInsightSeverity,
    DatabaseInsightType,
    DatabaseObservation,
    DatabaseSummary,
)


class DatabaseTelemetryCollector:
    def __init__(self, config: DatabaseTelemetryConfig | None = None) -> None:
        self.config = config or DatabaseTelemetryConfig()

        self.query_count = 0
        self.failed_query_count = 0
        self.total_duration_ms = 0.0
        self.slow_query_count = 0

        self.operation_counts: dict[str, int] = {}
        self.table_counts: dict[str, int] = {}

        self.fingerprints: dict[str, DatabaseFingerprintSummary] = {}
        self.capped = False
        self.dropped_fingerprint_count = 0

    def record(self, observation: DatabaseObservation) -> None:
        self.query_count += 1
        self.total_duration_ms += observation.duration_ms

        if not observation.success:
            self.failed_query_count += 1

        if observation.duration_ms >= self.config.slow_query_ms:
            self.slow_query_count += 1

        if observation.operation is not None:
            operation = observation.operation.value
            self.operation_counts[operation] = self.operation_counts.get(operation, 0) + 1

        if observation.table is not None:
            self.table_counts[observation.table] = (
                self.table_counts.get(observation.table, 0) + 1
            )

        self._record_fingerprint(observation)

    def to_summary(self) -> DatabaseSummary:
        return DatabaseSummary(
            query_count=self.query_count,
            failed_query_count=self.failed_query_count,
            total_duration_ms=self.total_duration_ms,
            slow_query_count=self.slow_query_count,
            unique_fingerprint_count=len(self.fingerprints),
            repeated_fingerprint_count=sum(
                1 for summary in self.fingerprints.values() if summary.count > 1
            ),
            operation_counts=self.operation_counts,
            table_counts=self.table_counts,
            top_queries=self._top_queries(),
            insights=self._build_insights(),
            capped=self.capped,
            dropped_fingerprint_count=self.dropped_fingerprint_count,
        )

    def _record_fingerprint(self, observation: DatabaseObservation) -> None:
        fingerprint_id = observation.fingerprint_id
        if fingerprint_id is None:
            return

        summary = self.fingerprints.get(fingerprint_id)
        if summary is None:
            if len(self.fingerprints) >= self.config.max_fingerprints_per_flow:
                self.capped = True
                self.dropped_fingerprint_count += 1
                return

            summary = DatabaseFingerprintSummary(
                fingerprint_id=fingerprint_id,
                statement_summary=observation.statement_summary,
                operation=observation.operation,
                table=observation.table,
            )
            self.fingerprints[fingerprint_id] = summary

        summary.count += 1
        summary.total_duration_ms += observation.duration_ms
        summary.max_duration_ms = max(summary.max_duration_ms, observation.duration_ms)
        summary.avg_duration_ms = summary.total_duration_ms / summary.count

        if observation.duration_ms >= self.config.slow_query_ms:
            summary.slow_count += 1

        if not observation.success:
            summary.failed_count += 1

    def _top_queries(self) -> list[DatabaseFingerprintSummary]:
        return sorted(
            self.fingerprints.values(),
            key=lambda summary: summary.total_duration_ms,
            reverse=True,
        )

    def _build_insights(self) -> list[DatabaseInsight]:
        insights: list[DatabaseInsight] = []

        for summary in self._top_queries():
            if len(insights) >= self.config.max_insights_per_flow:
                break

            if summary.max_duration_ms >= self.config.slow_query_ms:
                insights.append(
                    DatabaseInsight(
                        insight_type=DatabaseInsightType.SLOW_QUERY,
                        message=(
                            "Query fingerprint exceeded the slow query threshold."
                        ),
                        severity=DatabaseInsightSeverity.WARNING,
                        count=summary.slow_count,
                        query=summary.statement_summary,
                        table=summary.table,
                        fingerprintId=summary.fingerprint_id,
                        operation=summary.operation,
                        duration=summary.max_duration_ms,
                    )
                )

            if len(insights) >= self.config.max_insights_per_flow:
                break

            if summary.count >= self.config.n_plus_one_threshold:
                insights.append(
                    DatabaseInsight(
                        insight_type=DatabaseInsightType.POSSIBLE_N_PLUS_ONE,
                        message=(
                            "Query fingerprint repeated enough times to cross "
                            "the configured repetition threshold."
                        ),
                        severity=DatabaseInsightSeverity.WARNING,
                        count=summary.count,
                        query=summary.statement_summary,
                        table=summary.table,
                        fingerprintId=summary.fingerprint_id,
                        operation=summary.operation,
                        duration=summary.total_duration_ms,
                    )
                )

        if (
            len(insights) < self.config.max_insights_per_flow
            and self.capped
        ):
            insights.append(
                DatabaseInsight(
                    insight_type=DatabaseInsightType.MANY_UNIQUE_QUERIES,
                    message=(
                        "Unique query fingerprint tracking reached the configured cap."
                    ),
                    severity=DatabaseInsightSeverity.INFO,
                    count=self.dropped_fingerprint_count,
                )
            )

        return insights[: self.config.max_insights_per_flow]

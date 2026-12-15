
from datetime import datetime, timedelta, timezone
from collections import defaultdict

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from repositories.activity_repository import activity_repository
from repositories.page_repository import page_repository
from repositories.category_repository import category_repository

from browser_services.settings_service import SettingsService
from browser_services.analytics_service import AnalyticsService


class WellbeingService:

    def __init__(self, db: Session):

        self.db = db

        self.Activity = activity_repository.model
        self.Page = page_repository.model
        self.Category = category_repository.model

        self.settings_service = SettingsService(db)
        self.analytics_service = AnalyticsService(db)


    # 1. Get today's time range (UTC)

    def _get_today_range(self):

        now = datetime.now(timezone.utc).replace(
            tzinfo=None
        )

        start = now.replace(
            hour=0,
            minute=0,
            second=0,
            microsecond=0
        )

        end = start + timedelta(days=1)

        return start, end


    # 2. Get today's recorded activity

    def get_today_activity(self, profile_id: int):

        start, end = self._get_today_range()

        stmt = (
            select(
                self.Activity.started_at,
                self.Activity.ended_at,
                self.Activity.active_seconds,
                self.Page.domain,
                func.coalesce(
                    self.Category.productivity_type,
                    "unknown"
                ).label("productivity_type")
            )
            .select_from(self.Activity)
            .join(
                self.Page,
                self.Activity.page_id == self.Page.id
            )
            .outerjoin(
                self.Category,
                self.Page.categories_id == self.Category.id
            )
            .where(
                self.Activity.profile_id == profile_id,
                self.Activity.started_at < end,
                self.Activity.ended_at > start
            )
        )

        rows = self.db.execute(stmt).all()

        activity = []

        for row in rows:

            interval_seconds = (
                row.ended_at - row.started_at
            ).total_seconds()

            if interval_seconds <= 0:
                continue

            overlap_start = max(row.started_at, start)
            overlap_end = min(row.ended_at, end)

            overlap_seconds = max(
                0,
                (overlap_end - overlap_start).total_seconds()
            )

            seconds = int(
                min(row.active_seconds, interval_seconds)
                * overlap_seconds
                / interval_seconds
            )

            activity.append({
                "domain": row.domain,
                "productivity_type": row.productivity_type,
                "seconds": seconds
            })

        return activity


    # 3. Today's screen time

    def get_today_screen_time(self, profile_id: int):

        activity = self.get_today_activity(profile_id)

        return sum(
            item["seconds"] for item in activity
        )


    # 4. Productivity statistics

    def get_today_productivity(self, profile_id: int):

        activity = self.get_today_activity(profile_id)

        distribution = defaultdict(int)

        for item in activity:

            productivity_type = str(
                item["productivity_type"]
            ).strip().lower()

            distribution[productivity_type] += item["seconds"]

        total = sum(distribution.values())

        productive = distribution.get("productive", 0)

        distracting = (
            distribution.get("distracting", 0)
            + distribution.get("unproductive", 0)
        )

        score = round(
            productive / total * 100, 2
        ) if total else None

        return {
            "total_seconds": total,
            "productive_seconds": productive,
            "distracting_seconds": distracting,
            "productivity_score": score,
            "distribution": dict(distribution)
        }


    # 5. Websites consuming the most time

    def get_top_websites(
        self,
        profile_id: int,
        limit: int = 5
    ):

        if limit <= 0:
            raise ValueError("Limit must be positive")

        activity = self.get_today_activity(profile_id)

        domains = defaultdict(int)

        for item in activity:

            domains[item["domain"]] += item["seconds"]

        sorted_domains = sorted(
            domains.items(),
            key=lambda item: item[1],
            reverse=True
        )

        return [
            {
                "domain": domain,
                "active_seconds": seconds
            }
            for domain, seconds in sorted_domains[:limit]
        ]


    # 6. Configure daily screen-time goal

    def set_daily_goal(
        self,
        profile_id: int,
        minutes: int
    ):

        if type(minutes) is not int or not 1 <= minutes <= 1440:
            raise ValueError(
                "Goal must be between 1 and 1440 minutes"
            )

        return self.settings_service.set_setting(
            f"daily_goal_minutes_{profile_id}",
            minutes
        )


    # 7. Monitor daily goal progress

    def get_goal_progress(self, profile_id: int):

        goal_minutes = self.settings_service.get_setting(
            f"daily_goal_minutes_{profile_id}",
            None
        )

        if goal_minutes is None:

            return {
                "configured": False
            }

        goal_seconds = goal_minutes * 60

        used_seconds = self.get_today_screen_time(
            profile_id
        )

        percentage = round(
            used_seconds / goal_seconds * 100,
            2
        )

        return {
            "configured": True,
            "goal_seconds": goal_seconds,
            "used_seconds": used_seconds,
            "remaining_seconds": max(
                0,
                goal_seconds - used_seconds
            ),
            "progress_percentage": percentage,
            "limit_reached": used_seconds >= goal_seconds
        }


    # 8. Generate rule-based insights

    def get_insights(self, profile_id: int):

        productivity = self.get_today_productivity(
            profile_id
        )

        goal = self.get_goal_progress(profile_id)

        insights = []

        total = productivity["total_seconds"]

        if total == 0:

            return [
                "No browsing activity recorded today."
            ]

        score = productivity["productivity_score"]

        distracting = productivity["distracting_seconds"]

        if score is not None and score >= 70:

            insights.append(
                "Most of your recorded browsing time "
                "was spent on productive websites."
            )

        if distracting >= 3600:

            insights.append(
                "You have spent at least one hour on "
                "websites categorized as distracting."
            )

        if goal.get("limit_reached", False):

            insights.append(
                "You have reached your daily browsing "
                "time limit."
            )

        elif goal.get("progress_percentage", 0) >= 80:

            insights.append(
                "You are approaching your daily browsing "
                "time limit."
            )

        if not insights:

            insights.append(
                "Continue monitoring your browsing habits."
            )

        return insights


    # 9. Complete wellbeing dashboard

    def get_wellbeing_summary(self, profile_id: int):

        if not self.settings_service.is_wellbeing_enabled():

            return {
                "enabled": False,
                "profile_id": profile_id
            }

        return {
            "enabled": True,

            "profile_id": profile_id,

            "screen_time_seconds":
                self.get_today_screen_time(profile_id),

            "productivity":
                self.get_today_productivity(profile_id),

            "top_websites":
                self.get_top_websites(profile_id),

            "daily_goal":
                self.get_goal_progress(profile_id),

            "insights":
                self.get_insights(profile_id)
        }

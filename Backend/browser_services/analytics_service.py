
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from repositories.visit_repository import visit_repository
from repositories.page_repository import page_repository
from repositories.activity_repository import activity_repository
from repositories.category_repository import category_repository


class AnalyticsService:

    def __init__(self, db: Session):

        self.db = db

        self.Visit = visit_repository.model
        self.Page = page_repository.model
        self.Activity = activity_repository.model
        self.Category = category_repository.model


    # 1. Total visits

    def get_total_visits(self, profile_id: int):

        stmt = (
            select(func.count(self.Visit.id))
            .where(self.Visit.profile_id == profile_id)
        )

        return self.db.scalar(stmt) or 0


    # 2. Total unique pages

    def get_unique_pages(self, profile_id: int):

        stmt = (
            select(
                func.count(
                    func.distinct(self.Visit.page_id)
                )
            )
            .where(self.Visit.profile_id == profile_id)
        )

        return self.db.scalar(stmt) or 0


    # 3. Most visited domains

    def get_top_domains(
        self,
        profile_id: int,
        limit: int = 10
    ):

        visit_count = func.count(self.Visit.id)

        stmt = (
            select(
                self.Page.domain,
                visit_count.label("visits")
            )
            .join(
                self.Visit,
                self.Visit.page_id == self.Page.id
            )
            .where(self.Visit.profile_id == profile_id)
            .group_by(self.Page.domain)
            .order_by(visit_count.desc())
            .limit(limit)
        )

        results = self.db.execute(stmt).all()

        return [
            {
                "domain": row.domain,
                "visits": row.visits
            }
            for row in results
        ]


    # 4. Daily browsing trends (UTC)

    def get_daily_visits(
        self,
        profile_id: int,
        days: int = 7
    ):

        if days <= 0:
            raise ValueError("Days must be positive")

        today = datetime.now(timezone.utc).date()

        start_date = today - timedelta(days=days - 1)
        end_date = today + timedelta(days=1)

        visit_date = func.date(self.Visit.visited_at)

        stmt = (
            select(
                visit_date.label("date"),
                func.count(self.Visit.id).label("visits")
            )
            .where(
                self.Visit.profile_id == profile_id,
                self.Visit.visited_at >= datetime.combine(
                    start_date, datetime.min.time()
                ),
                self.Visit.visited_at < datetime.combine(
                    end_date, datetime.min.time()
                )
            )
            .group_by(visit_date)
            .order_by(visit_date)
        )

        results = self.db.execute(stmt).all()

        counts = {
            row.date: row.visits
            for row in results
        }

        return [
            {
                "date": (start_date + timedelta(days=i)).isoformat(),
                "visits": counts.get(
                    (start_date + timedelta(days=i)).isoformat(), 0
                )
            }
            for i in range(days)
        ]


    # 5. Category distribution

    def get_category_distribution(self, profile_id: int):

        category_name = func.coalesce(
            self.Category.name,
            "Uncategorized"
        )

        visit_count = func.count(self.Visit.id)

        stmt = (
            select(
                category_name.label("category"),
                visit_count.label("visits")
            )
            .select_from(self.Visit)
            .join(
                self.Page,
                self.Visit.page_id == self.Page.id
            )
            .outerjoin(
                self.Category,
                self.Page.categories_id == self.Category.id
            )
            .where(self.Visit.profile_id == profile_id)
            .group_by(category_name)
            .order_by(visit_count.desc())
        )

        results = self.db.execute(stmt).all()

        return [
            {
                "category": row.category,
                "visits": row.visits
            }
            for row in results
        ]


    # 6. Total recorded active time

    def get_total_active_time(self, profile_id: int):

        stmt = (
            select(func.sum(self.Activity.active_seconds))
            .where(self.Activity.profile_id == profile_id)
        )

        return self.db.scalar(stmt) or 0


    # 7. Active time by productivity type

    def get_productivity_distribution(self, profile_id: int):

        productivity_type = func.coalesce(
            self.Category.productivity_type,
            "unknown"
        )

        active_time = func.sum(
            self.Activity.active_seconds
        )

        stmt = (
            select(
                productivity_type.label("type"),
                active_time.label("seconds")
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
            .where(self.Activity.profile_id == profile_id)
            .group_by(productivity_type)
        )

        results = self.db.execute(stmt).all()

        total = sum(row.seconds or 0 for row in results)

        return [
            {
                "type": row.type,
                "seconds": row.seconds or 0,
                "percentage": round(
                    ((row.seconds or 0) / total) * 100,
                    2
                ) if total else 0
            }
            for row in results
        ]


    # 8. Complete dashboard summary

    def get_dashboard_summary(self, profile_id: int):

        return {
            "profile_id": profile_id,

            "total_visits": self.get_total_visits(
                profile_id
            ),

            "unique_pages": self.get_unique_pages(
                profile_id
            ),

            "total_active_seconds": self.get_total_active_time(
                profile_id
            ),

            "top_domains": self.get_top_domains(
                profile_id
            ),

            "daily_visits": self.get_daily_visits(
                profile_id
            ),

            "category_distribution": self.get_category_distribution(
                profile_id
            ),

            "productivity_distribution": self.get_productivity_distribution(
                profile_id
            )
        }

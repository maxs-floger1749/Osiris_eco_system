"""Initial domain schema."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None
def upgrade():
    op.create_table("organizations", sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True), sa.Column("name", sa.String(200), nullable=False, unique=True), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("sources", sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True), sa.Column("organization_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="RESTRICT")), sa.Column("title", sa.String(240), nullable=False), sa.Column("uri", sa.String(2000)), sa.Column("kind", sa.Enum("open_web", "document", "public_dataset", "authorized_archive", name="source_kind"), nullable=False), sa.Column("description", sa.Text()), sa.Column("status", sa.Enum("unreviewed", "reviewed", "rejected", name="source_status"), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_sources_title", "sources", ["title"])
    op.create_table("claims", sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True), sa.Column("organization_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="RESTRICT")), sa.Column("source_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("sources.id", ondelete="RESTRICT"), nullable=False), sa.Column("text", sa.Text(), nullable=False), sa.Column("status", sa.Enum("proposed", "supported", "disputed", "rejected", name="review_status"), nullable=False), sa.Column("confidence_note", sa.String(1000)), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_claims_status", "claims", ["status"])
    op.create_table("audit_events", sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True), sa.Column("organization_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="RESTRICT")), sa.Column("actor", sa.String(200), nullable=False), sa.Column("action", sa.String(100), nullable=False), sa.Column("object_type", sa.String(100), nullable=False), sa.Column("object_id", sa.String(100), nullable=False), sa.Column("details", sa.Text()), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_audit_events_created_at", "audit_events", ["created_at"])
def downgrade():
    op.drop_index("ix_audit_events_created_at", table_name="audit_events")
    op.drop_table("audit_events")
    op.drop_index("ix_claims_status", table_name="claims")
    op.drop_table("claims")
    op.drop_index("ix_sources_title", table_name="sources")
    op.drop_table("sources")
    op.drop_table("organizations")
    bind = op.get_bind()
    for enum_name in ("review_status", "source_status", "source_kind"):
        sa.Enum(name=enum_name).drop(bind, checkfirst=True)

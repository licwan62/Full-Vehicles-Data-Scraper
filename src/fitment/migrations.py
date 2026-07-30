from __future__ import annotations

MIGRATIONS: tuple[tuple[int, str, str], ...] = (
    (
        1,
        "phase2_core_cache",
        """
        CREATE TABLE dimension_groups (
            dimension_group_id TEXT PRIMARY KEY,
            physical_signature TEXT NOT NULL UNIQUE,
            canonical_make TEXT NOT NULL,
            canonical_model TEXT NOT NULL,
            generation TEXT NOT NULL,
            body_code TEXT NOT NULL DEFAULT '',
            normalized_body_style TEXT NOT NULL,
            doors INTEGER,
            facelift_stage TEXT NOT NULL DEFAULT '',
            wheelbase_class TEXT NOT NULL DEFAULT '',
            roof_class TEXT NOT NULL DEFAULT '',
            cab_class TEXT NOT NULL DEFAULT '',
            bed_class TEXT NOT NULL DEFAULT '',
            rear_wheel_class TEXT NOT NULL DEFAULT '',
            widebody_class TEXT NOT NULL DEFAULT '',
            external_package TEXT NOT NULL DEFAULT '',
            year_start TEXT NOT NULL DEFAULT '',
            year_end TEXT NOT NULL DEFAULT '',
            length_mm INTEGER NOT NULL CHECK (length_mm > 0),
            width_mm INTEGER NOT NULL CHECK (width_mm > 0),
            height_mm INTEGER NOT NULL CHECK (height_mm > 0),
            width_basis TEXT NOT NULL CHECK (width_basis = 'WITHOUT_MIRRORS'),
            dimension_source TEXT NOT NULL,
            source_url TEXT NOT NULL,
            locked INTEGER NOT NULL DEFAULT 1 CHECK (locked IN (0, 1)),
            created_batch TEXT NOT NULL,
            created_at TEXT NOT NULL,
            supersedes_group_id TEXT REFERENCES dimension_groups(dimension_group_id)
        );

        CREATE TABLE body_boundaries (
            boundary_id TEXT PRIMARY KEY,
            family_key TEXT NOT NULL,
            branch_key TEXT NOT NULL,
            dimension_group_id TEXT REFERENCES dimension_groups(dimension_group_id),
            canonical_make TEXT NOT NULL,
            canonical_model TEXT NOT NULL,
            generation TEXT NOT NULL DEFAULT '',
            body_code TEXT NOT NULL DEFAULT '',
            normalized_body_style TEXT NOT NULL,
            doors INTEGER,
            year_start TEXT NOT NULL DEFAULT '',
            year_end TEXT NOT NULL DEFAULT '',
            facelift_stage TEXT NOT NULL DEFAULT '',
            wheelbase_class TEXT NOT NULL DEFAULT '',
            roof_class TEXT NOT NULL DEFAULT '',
            cab_class TEXT NOT NULL DEFAULT '',
            bed_class TEXT NOT NULL DEFAULT '',
            rear_wheel_class TEXT NOT NULL DEFAULT '',
            widebody_class TEXT NOT NULL DEFAULT '',
            external_package TEXT NOT NULL DEFAULT '',
            physical_difference INTEGER NOT NULL CHECK (physical_difference IN (0, 1)),
            same_dimensions_as_branch TEXT NOT NULL DEFAULT '',
            confidence TEXT NOT NULL CHECK (confidence IN ('HIGH', 'MEDIUM', 'LOW')),
            verified INTEGER NOT NULL DEFAULT 0 CHECK (verified IN (0, 1)),
            coverage_complete INTEGER NOT NULL DEFAULT 0 CHECK (coverage_complete IN (0, 1)),
            source_name TEXT NOT NULL DEFAULT '',
            source_url TEXT NOT NULL DEFAULT '',
            created_batch TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE source_registry (
            source_id TEXT PRIMARY KEY,
            source_name TEXT NOT NULL,
            domain TEXT NOT NULL DEFAULT '',
            priority INTEGER NOT NULL,
            preferred_for TEXT NOT NULL DEFAULT '',
            market_scope TEXT NOT NULL DEFAULT '',
            year_strength TEXT NOT NULL DEFAULT '',
            body_type_strength TEXT NOT NULL DEFAULT '',
            width_basis_reliability TEXT NOT NULL DEFAULT '',
            requires_crosscheck INTEGER NOT NULL DEFAULT 0 CHECK (requires_crosscheck IN (0, 1)),
            enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1))
        );

        CREATE TABLE source_usage_stats (
            source_id TEXT PRIMARY KEY REFERENCES source_registry(source_id),
            attempt_count INTEGER NOT NULL DEFAULT 0,
            access_success_count INTEGER NOT NULL DEFAULT 0,
            direct_page_count INTEGER NOT NULL DEFAULT 0,
            complete_dimensions_count INTEGER NOT NULL DEFAULT 0,
            width_basis_confirmed_count INTEGER NOT NULL DEFAULT 0,
            pdf_parse_success_count INTEGER NOT NULL DEFAULT 0,
            http_403_count INTEGER NOT NULL DEFAULT 0,
            conflict_count INTEGER NOT NULL DEFAULT 0,
            total_duration_ms INTEGER NOT NULL DEFAULT 0,
            average_duration_ms REAL NOT NULL DEFAULT 0,
            last_success_at TEXT,
            last_failure_reason TEXT
        );

        CREATE TABLE model_aliases (
            alias_key TEXT PRIMARY KEY,
            canonical_make TEXT NOT NULL,
            canonical_model TEXT NOT NULL,
            generation TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT 'config',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE ktype_mappings (
            mapping_id TEXT PRIMARY KEY,
            ktype TEXT NOT NULL,
            family_key TEXT NOT NULL,
            physical_signature TEXT NOT NULL DEFAULT '',
            normalized_body_style TEXT NOT NULL,
            generation TEXT NOT NULL DEFAULT '',
            body_code TEXT NOT NULL DEFAULT '',
            doors INTEGER,
            dimension_group_id TEXT REFERENCES dimension_groups(dimension_group_id),
            match_confidence TEXT NOT NULL CHECK (match_confidence IN ('HIGH', 'MEDIUM', 'LOW')),
            notes TEXT NOT NULL DEFAULT '',
            iteration_status TEXT NOT NULL CHECK (iteration_status IN ('READY', 'PENDING')),
            created_batch TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE batch_runs (
            run_id TEXT PRIMARY KEY,
            batch_id TEXT NOT NULL,
            phase TEXT NOT NULL,
            status TEXT NOT NULL,
            started_at TEXT NOT NULL,
            completed_at TEXT,
            summary_json TEXT NOT NULL DEFAULT '{}'
        );

        CREATE TABLE research_audit (
            audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
            batch_id TEXT NOT NULL,
            cluster_id TEXT NOT NULL,
            status TEXT NOT NULL,
            result_json TEXT NOT NULL,
            applied_at TEXT NOT NULL
        );

        CREATE TABLE cache_audit_log (
            audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
            batch_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            details_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """,
    ),
    (
        2,
        "phase2_cache_indexes",
        """
        CREATE INDEX idx_dimension_signature ON dimension_groups(physical_signature);
        CREATE INDEX idx_boundary_family ON body_boundaries(family_key, verified, confidence);
        CREATE INDEX idx_boundary_group ON body_boundaries(dimension_group_id);
        CREATE INDEX idx_mapping_ktype_family ON ktype_mappings(ktype, family_key);
        CREATE INDEX idx_research_audit_batch ON research_audit(batch_id, cluster_id);
        CREATE INDEX idx_cache_audit_batch ON cache_audit_log(batch_id, event_type);
        """,
    ),
    (
        3,
        "phase2_research_failure_classification",
        """
        ALTER TABLE research_audit
            ADD COLUMN failure_stage TEXT NOT NULL DEFAULT '';
        ALTER TABLE research_audit
            ADD COLUMN failure_reason TEXT NOT NULL DEFAULT '';
        CREATE INDEX idx_research_audit_result
            ON research_audit(batch_id, cluster_id, result_json);
        """,
    ),
)

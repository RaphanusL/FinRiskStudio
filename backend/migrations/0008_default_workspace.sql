ALTER TABLE workspaces ADD COLUMN is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1));
CREATE UNIQUE INDEX idx_workspaces_single_default ON workspaces(is_default) WHERE is_default = 1;

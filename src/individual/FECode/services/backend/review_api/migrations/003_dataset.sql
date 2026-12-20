-- A marked volume can never be reused across the remote demo and the private archive.
CREATE TABLE panel.dataset (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    purpose text NOT NULL CHECK (purpose IN ('demo','archive'))
);

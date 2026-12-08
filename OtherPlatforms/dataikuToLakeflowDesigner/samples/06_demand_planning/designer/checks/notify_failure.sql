-- Conditional step (runs only when a check failed): quarantine marker in the scenario audit table.
INSERT INTO daphnedemos_catalog.mig_cx_dku_01.scenario_audit SELECT current_timestamp(), 'WEEKLY_DEMAND_REFRESH', 'QUARANTINED';

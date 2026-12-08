INSERT OVERWRITE daphnedemos_catalog.mig_cx_infa_03.lo_run_control SELECT CAST(:p_as_of AS DATE) AS as_of;

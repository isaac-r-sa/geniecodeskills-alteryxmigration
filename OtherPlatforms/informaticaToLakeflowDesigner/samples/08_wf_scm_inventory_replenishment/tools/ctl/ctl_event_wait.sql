SELECT assert_true(EXISTS (SELECT 1 FROM daphnedemos_catalog.mig_cx_infa_02.ops_event_log WHERE event_name = 'ASN_READY'), 'ASN_READY event not raised');

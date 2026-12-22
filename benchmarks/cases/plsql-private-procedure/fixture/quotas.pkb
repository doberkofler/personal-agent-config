CREATE OR REPLACE
PACKAGE BODY quotas IS
	g_daily NUMBER;
	g_monthly NUMBER;

	PROCEDURE set_daily(p_limit IN NUMBER) IS
	BEGIN
		IF p_limit < 0 THEN
			raise_application_error(-20042, 'Negative limit');
		END IF;
		g_daily := p_limit;
	END set_daily;

	PROCEDURE set_monthly(p_limit IN NUMBER) IS
	BEGIN
		IF p_limit < 0 THEN
			raise_application_error(-20042, 'Negative limit');
		END IF;
		g_monthly := p_limit;
	END set_monthly;
END quotas;
/

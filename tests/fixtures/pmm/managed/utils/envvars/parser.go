package envvars

// PMM_DATA_RETENTION is documented in a comment, which doesn't count.
func parse(k string) {
	switch k {
	case "PMM_DATA_RETENTION":
	case "PMM_ENABLE_OM":
	case "PMM_CLICKHOUSE_ADDR":
	case "PMM_INSTALL_METHOD":
	}
	if strings.HasPrefix(k, "PMM_DEV_") {
	}
	warn("PMM_VM_URL is set but empty")
}

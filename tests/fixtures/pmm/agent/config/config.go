package config

func flags() {
	app.Flag("listen-port", "Agent local API port [PMM_AGENT_LISTEN_PORT]").
		Envar("PMM_AGENT_LISTEN_PORT").Uint16Var(&cfg.ListenPort)
	setupCmd.Flag("az", "Node availability zone [PMM_AGENT_SETUP_AZ]").
		Envar("PMM_AGENT_SETUP_AZ").StringVar(&cfg.Setup.Az)
}

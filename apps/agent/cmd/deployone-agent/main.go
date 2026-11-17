// Command deployone-agent is the Euron Open DeployOne server agent: a small, dependency
// free binary that runs on each registered server, connects out to the control plane's
// agent gateway, and runs only the signed operations in internal/ops.
package main

import (
	"context"
	"flag"
	"fmt"
	"log"
	"os"
	"os/signal"
	"syscall"

	"github.com/euron-sde-team/euron-open-deployone/apps/agent/internal/agent"
)

// version is set at build time (-ldflags "-X main.version=...").
var version = "0.1.0"

func main() {
	log.SetFlags(log.LstdFlags | log.LUTC)
	if len(os.Args) < 2 {
		fmt.Fprintln(os.Stderr, "usage: deployone-agent run --config /etc/deployone/agent.json | version")
		os.Exit(2)
	}
	switch os.Args[1] {
	case "version":
		fmt.Println(version)
	case "run":
		fs := flag.NewFlagSet("run", flag.ExitOnError)
		path := fs.String("config", "/etc/deployone/agent.json", "configuration file")
		_ = fs.Parse(os.Args[2:])
		cfg, err := agent.LoadConfig(*path)
		if err != nil {
			log.Fatal(err)
		}
		ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
		defer stop()
		log.Printf("deployone-agent %s for server %s, gateway %s", version, cfg.ServerID, cfg.GatewayURL)
		if err := agent.Run(ctx, cfg, version); err != nil {
			log.Fatal(err)
		}
	default:
		fmt.Fprintf(os.Stderr, "unknown command %q\n", os.Args[1])
		os.Exit(2)
	}
}

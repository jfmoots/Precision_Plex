# Precision Plex v5.5.32 - CAN-guided full slide travel

Full extension and retraction on the reference split installation now release on a matching CAN drive stop. HA also watches CAN during direct Bluetooth fallback. Jog, intermediate positions and awning behavior remain separate. Stops alone do not establish endpoints.

Install via HACS, restart HA and update both ESPs to [v0.6.16](https://github.com/jfmoots/esphome_precision_plex_lin/releases/tag/v0.6.16) before operating. Review the [setup and safeguards](https://github.com/jfmoots/esphome_precision_plex_lin/blob/v0.6.16/docs/can-full.md). Full requests can exceed configured travel times. Supervise movement and keep the factory controls available.

[Full Workbench](https://github.com/jfmoots/esphome_precision_plex_lin/blob/v0.6.16/dashboards/lin_workbench.yaml) · [Slides view](https://github.com/jfmoots/esphome_precision_plex_lin/blob/v0.6.16/dashboards/sofa-diagnostics-view.yaml)

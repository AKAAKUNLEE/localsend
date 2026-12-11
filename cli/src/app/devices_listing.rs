//! The non-interactive `devices` command: discovers for a moment, then lists
//! the paired and discovered devices, as text or as one JSON object.

use super::devices::channel_hosts;
use super::discovery;
use super::{AppEvent, Network, spawn_staged_discovery, start_network, stop_network};
use crate::device_list::{DIRECTION_LEGEND, DeviceHost, host_label};
use crate::sanitize;
use crate::slots::{Slots, slot_label};
use crate::storage::Repository;
use crate::ui::{Category, Ui};
use localsend::discovery::{DiscoveryEvent, DiscoveryHandle, Outbound};
use localsend::http::server::v2::ServerEventV2;
use serde::Serialize;
use tokio::sync::mpsc;

/// A device as listed: the fields shared by the text and the JSON output.
struct ListedDevice {
    fingerprint: String,
    alias: String,
    slot: Option<u8>,
    paired: bool,
    hosts: Vec<DeviceHost>,
}

/// The paired and the discovered devices, snapshotted after discovery.
struct Listing {
    paired: Vec<ListedDevice>,
    discovered: Vec<ListedDevice>,
}

/// The `--json` shape: `{"paired":[…],"discovered":[…]}`.
#[derive(Serialize)]
struct JsonListing {
    paired: Vec<JsonDevice>,
    discovered: Vec<JsonDevice>,
}

#[derive(Serialize)]
struct JsonDevice {
    fingerprint: String,
    alias: String,
    slot: Option<u8>,
    paired: bool,
    hosts: Vec<JsonHost>,
}

/// One address of a device, with what is known about each direction of it.
#[derive(Serialize)]
struct JsonHost {
    host: String,

    /// `reachable`, `untested` or `failed`.
    outbound: &'static str,

    /// Whether the device reached this device from the address.
    inbound: bool,
}

pub(super) async fn run(mut storage: Repository, json: bool) -> anyhow::Result<()> {
    let identity = storage.identity.clone();
    let mut ui = match json {
        true => Ui::silent(),
        false => Ui::new(),
    };
    let (events_tx, mut events_rx) = mpsc::channel::<AppEvent>(64);
    let Network {
        server,
        server_stop_tx,
        server_tx: _,
        mut server_rx,
        discovery,
        mut discovery_rx,
        discovery_stop_tx,
    } = start_network(&identity).await?;
    spawn_staged_discovery(
        discovery.clone(),
        events_tx.clone(),
        storage.paired.known_http_channels(),
        identity.port,
    );

    let mut slots = Slots::new();
    let mut unreachable = discovery::UnreachableNotices::new();
    loop {
        let event = tokio::select! {
            Some(event) = events_rx.recv() => event,
            Some(event) = server_rx.recv() => AppEvent::Server(event),
            Some(event) = discovery_rx.recv() => AppEvent::Discovery(event),
            else => break,
        };
        match event {
            AppEvent::Discovery(DiscoveryEvent::Discovered { device }) => {
                let slot = slots.assign(&device.fingerprint);
                discovery::refresh_paired_channels(
                    &mut ui,
                    &mut storage.paired,
                    &discovery,
                    &device.fingerprint,
                );
                let host = device
                    .http()
                    .map(|http| http.host.as_str())
                    .unwrap_or("unknown address");
                ui.log(
                    Category::Discovery,
                    &format!(
                        "[{}] {} ({host})",
                        slot_label(slot),
                        sanitize::single_line(&device.alias)
                    ),
                );
            }
            AppEvent::Discovery(DiscoveryEvent::Updated { device }) => {
                // Also after a failed request: it changed the channel ranking.
                discovery::refresh_paired_channels(
                    &mut ui,
                    &mut storage.paired,
                    &discovery,
                    &device.fingerprint,
                );
            }
            AppEvent::Discovery(DiscoveryEvent::Unreachable { device, error }) => {
                discovery::log_unreachable(&mut ui, &mut unreachable, &device, &error);
            }
            AppEvent::Discovery(DiscoveryEvent::MulticastFailed) => ui.log(
                Category::Discovery,
                "Multicast stopped, no longer hearing announcements",
            ),
            // Peers answer the startup announcement by registering here.
            AppEvent::Server(ServerEventV2::Register { ip, info }) => {
                discovery::device_confirmed(
                    &discovery,
                    &storage.identity.fingerprint,
                    ip.to_string(),
                    info,
                );
            }
            AppEvent::Server(ServerEventV2::ListenerFailed { error }) => {
                ui.log(Category::Receive, &format!("Server stopped: {error}"));
            }
            AppEvent::DiscoveryFinished => break,
            AppEvent::Log { category, text } => ui.log(category, &text),
            // No keyboard, no receive session and no web link in this mode.
            AppEvent::Key(_)
            | AppEvent::Server(_)
            | AppEvent::Web(_)
            | AppEvent::ReceiveFileResult { .. }
            | AppEvent::Tick
            | AppEvent::SendDialed { .. }
            | AppEvent::SendSessionStarted { .. }
            | AppEvent::SendEnded { .. } => {}
        }
    }
    ui.set_status(None);
    stop_network(&server, Some(server_stop_tx), &discovery, discovery_stop_tx).await;

    let listing = build_listing(&storage, &discovery, &slots);
    match json {
        true => println!("{}", serde_json::to_string(&JsonListing::from(&listing))?),
        false => print_listing(&listing),
    }
    Ok(())
}

/// Snapshots the paired devices (with the live address of those that were
/// discovered in this run), then the discovered devices that are not paired.
fn build_listing(storage: &Repository, discovery: &DiscoveryHandle, slots: &Slots) -> Listing {
    let mut paired = Vec::new();
    for (fingerprint, stored) in storage.paired.iter() {
        let live = discovery.device_by_fingerprint(fingerprint);
        paired.push(ListedDevice {
            fingerprint: fingerprint.clone(),
            alias: live
                .as_ref()
                .map(|device| sanitize::single_line(&device.device.alias))
                .unwrap_or_else(|| sanitize::single_line(&stored.alias)),
            slot: slots.get(fingerprint),
            paired: true,
            hosts: live
                .as_ref()
                .map(|device| channel_hosts(device))
                .unwrap_or_default(),
        });
    }
    let discovered = discovery
        .devices()
        .into_iter()
        .filter(|device| !storage.paired.contains(&device.device.fingerprint))
        .map(|device| ListedDevice {
            fingerprint: device.device.fingerprint.clone(),
            alias: sanitize::single_line(&device.device.alias),
            slot: slots.get(&device.device.fingerprint),
            paired: false,
            hosts: channel_hosts(&device),
        })
        .collect();
    Listing {
        paired,
        discovered,
    }
}

impl From<&Listing> for JsonListing {
    fn from(listing: &Listing) -> Self {
        Self {
            paired: listing.paired.iter().map(JsonDevice::from).collect(),
            discovered: listing.discovered.iter().map(JsonDevice::from).collect(),
        }
    }
}

impl From<&ListedDevice> for JsonDevice {
    fn from(device: &ListedDevice) -> Self {
        Self {
            fingerprint: device.fingerprint.clone(),
            alias: device.alias.clone(),
            slot: device.slot,
            paired: device.paired,
            hosts: device.hosts.iter().map(JsonHost::from).collect(),
        }
    }
}

impl From<&DeviceHost> for JsonHost {
    fn from(host: &DeviceHost) -> Self {
        Self {
            host: host.host.clone(),
            outbound: match host.state.outbound {
                Outbound::Reachable(_) => "reachable",
                Outbound::Untested => "untested",
                Outbound::Failed(_) => "failed",
            },
            inbound: host.state.inbound.is_some(),
        }
    }
}

/// Prints the listing in the same layout as the interactive device list.
fn print_listing(listing: &Listing) {
    println!("Paired:");
    print_section(&listing.paired);
    println!();
    println!("Discovered:");
    print_section(&listing.discovered);
    println!();
    println!("{DIRECTION_LEGEND}");
}

fn print_section(devices: &[ListedDevice]) {
    if devices.is_empty() {
        println!("  (none)");
        return;
    }
    for device in devices {
        let hosts = match device.hosts.is_empty() {
            true => "offline".to_string(),
            false => device
                .hosts
                .iter()
                .map(host_label)
                .collect::<Vec<_>>()
                .join(", "),
        };
        println!("  [{}] {} ({hosts})", slot_label(device.slot), device.alias);
    }
}

#[cfg(test)]
mod tests {
    use super::{JsonListing, ListedDevice, Listing};
    use crate::device_list::DeviceHost;
    use localsend::discovery::{ChannelState, Outbound};
    use std::time::SystemTime;

    #[test]
    fn serializes_the_documented_shape() {
        let now = SystemTime::now();
        let listing = Listing {
            paired: vec![ListedDevice {
                fingerprint: "tomato".to_string(),
                alias: "Cute Tomato".to_string(),
                slot: Some(1),
                paired: true,
                hosts: vec![DeviceHost {
                    host: "192.168.0.10".to_string(),
                    state: ChannelState {
                        outbound: Outbound::Reachable(now),
                        inbound: Some(now),
                    },
                }],
            }],
            discovered: vec![ListedDevice {
                fingerprint: "cherry".to_string(),
                alias: "Wise Cherry".to_string(),
                slot: None,
                paired: false,
                hosts: Vec::new(),
            }],
        };

        let json = serde_json::to_value(JsonListing::from(&listing)).unwrap();

        assert_eq!(
            json,
            serde_json::json!({
                "paired": [{
                    "fingerprint": "tomato",
                    "alias": "Cute Tomato",
                    "slot": 1,
                    "paired": true,
                    "hosts": [{"host": "192.168.0.10", "outbound": "reachable", "inbound": true}]
                }],
                "discovered": [{
                    "fingerprint": "cherry",
                    "alias": "Wise Cherry",
                    "slot": null,
                    "paired": false,
                    "hosts": []
                }]
            })
        );
    }
}

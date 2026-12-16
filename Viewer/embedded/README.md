Parts to make the chipsee embedded panel computer work for this
=====

* Relevant software packages/deps
* System config for the device (eg, autologin, power saving, touch screen config, networking, watchdog)


Comms Architecture
======

Panel computer runs the hexnet gateway and the instrument. Sits on the ethernet network.
USB-C device port provides a MIDI and an ethernet device, which is bridged to that network.
Also runs RTP-MIDI to receive MIDI.
Instrument takes input from *all* midi devices - beatstep pro, RTP, and USB.
Clock/sync messages coming in from RTP, USB, and MIDI are forwarded to the beatstep pro.
Beatstep pro's clock/sync messages are also sent out to RTP and USB-MIDI.


BSP is local controller. External is USB and RTP. RTP can be over ethernet USB or over USB directly.

Any sync that comes in from one of these, gets echoed to the others.
Same for remotes and notes and program changes.

Instrument has a 'sync source' - local or external (usb/rtp).
The sync messages that come in from local get echoed to external, and vice versa.

Can run standalone with just the local controller. Can receive a MIDI clock over RTP-MIDI which gets forwarded to the controller.

So MIDI sync received from anywhere always gets forwarded to the controller.

Can attach laptop to USB port, and ethernet to CDJ network. That gets laptop access to sync information, and happens naturally without any thoughts about MIDI.

MIDI (notes/CCs) can come in from laptop over USB, local controller, or from RTP-MIDI over the network, that MIDI can be sent to the instrument.

The only thing that cares about sync is the local controller. Sync coming in from RTP MIDI or USB get routed there unconditionally.

MIDI notes don't get forwarded anywhere. Notes are coming from RTP, USB, or local, only go to the instrument. They just all get combined.

Simplifying constraint:
* Laptop never receives MIDI from embedded thing. Even if local controller is present. If you want laptop to get something from local controller, plug local controller into laptop.
* Laptop cannot use us as a USB bridge to RTP-MIDI or vice versa. In the case where we have MIDI coming in over RTP-MIDI, laptop can get at that over ethernet, but not through our USB interface.

Hmm, is there actually any reason to have RTP-MIDI support at all?
If laptop could be connected over ethernet but not over USB for some reason, that might be useful. Or we could just always assume that if it's being used, the laptop is close enough to use USB-C. Or we could force absolutely everything onto ethernet.

Okay, no. We can be used as a USB-ethernet bridge for simple convenience. Laptops don't have ethernet anymore and would likely want it for multiple reasons.

With that, we can have RTP-MIDI as a way for the laptop to communicate with the instrument.


Okay, fine. Leave it in there. RTP-MIDI and USB both are ways laptop can send MIDI to the instrument.
Local controller also sends MIDI to the instrument.
There is no forwarding of notes/ccs. Sync coming in from RTP or USB goes to local.
Do we want sync coming in from RTP going to USB?
Sync coming in from RTP goes to USB?

Why not Sync coming in from anywhere goes to everywhere else?
Notes coming in from anywhere go to instrument. Can that just be it?

Notes never get out. if you want laptop doing control of the lights, plug local controller into the laptop.
Only exception is for sync.
There's risk of creating a loop with the USB and RTP-MIDI stuff.



Beat link trigger can also run on the thingy and send sync information to the local controller.


We could just say no to RTP-MIDI completely.
USB-C provides an ethernet passthrough and a MIDI device to control the instrument with.


Command to start on the thingy:
WEBKIT_DISABLE_DMABUF_RENDERER=1 uv run -m pylattice.instrument --full-screen
// Simple stand-ins for IHP's pad cells, for simulation without the PDK.
// SPDX-License-Identifier: Apache-2.0
`default_nettype none
module sg13g2_IOPadIn (output wire p2c, inout wire pad); assign p2c = pad; endmodule
module sg13g2_IOPadOut30mA (input wire c2p, inout wire pad); assign pad = c2p; endmodule
module sg13g2_IOPadVdd (); endmodule
module sg13g2_IOPadVss (); endmodule
module sg13g2_IOPadIOVdd (); endmodule
module sg13g2_IOPadIOVss (); endmodule
`default_nettype wire

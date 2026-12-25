{
  description = "Developer shell for better Tikit developing.";

  inputs = {
    pkgs.url = "github:nixos/nixpkgs?ref=nixos-unstable";
  };

  outputs = { self, pkgs }:
    let
      system = "x86_64-linux";
    in {
      devShells.${system}.default = pkgs.mkShell {
        packages = with pkgs; [
          uv
          git
          cacert
        ];

        SSL_CERT_FILE = "/etc/ssl/certs/ca-certificates.crt";

        shellHook = ''
          export SSL_CERT_FILE=$SSL_CERT_FILE   
        '';
      }; 
    };
}

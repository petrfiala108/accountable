import { Canvas } from "@react-three/fiber";
import { Html, OrbitControls } from "@react-three/drei";
import type { LocationOut, LocationStateOut } from "../api/types";
import { BAND_COLOURS, bandFor } from "../lib/bands";
import { formatStress } from "../lib/format";

interface Props {
  lengthMm: number;
  diameterMm: number;
  locations: LocationOut[];
  values: LocationStateOut[];
  selected: string | null;
  onSelect(id: string): void;
}

/** Phase 1 placeholder geometry: the shell as a translucent cylinder built in code.
 * The real glb from the precompute replaces it in phase 7. */
export function ExchangerView({
  lengthMm,
  diameterMm,
  locations,
  values,
  selected,
  onSelect,
}: Props) {
  const L = lengthMm / 1000;
  const R = diameterMm / 2000;
  const byId = new Map(values.map((v) => [v.id, v]));
  return (
    <div className="view3d" data-testid="view3d">
      <Canvas camera={{ position: [0, 2.2, 6.5], fov: 45 }}>
        <ambientLight intensity={0.8} />
        <directionalLight position={[3, 5, 4]} intensity={1.2} />
        <mesh rotation={[0, 0, Math.PI / 2]}>
          <cylinderGeometry args={[R, R, L, 48, 1, true]} />
          <meshStandardMaterial color="#9fb6bd" transparent opacity={0.25} side={2} />
        </mesh>
        {[-L / 2, L / 2].map((x) => (
          <mesh key={x} position={[x, 0, 0]} rotation={[0, 0, Math.PI / 2]}>
            <cylinderGeometry args={[R * 1.02, R * 1.02, 0.08, 48]} />
            <meshStandardMaterial color="#073B4C" transparent opacity={0.6} />
          </mesh>
        ))}
        {locations.map((loc) => {
          const v = byId.get(loc.id);
          const util = v?.utilisation;
          const colour = util == null ? "#cdd8db" : BAND_COLOURS[bandFor("utilisation", util)];
          const [x, y, z] = loc.position_mm.map((c) => c / 1000) as [number, number, number];
          return (
            <group key={loc.id} position={[x - L / 2, y, z]}>
              <mesh onClick={() => onSelect(loc.id)}>
                <sphereGeometry args={[0.09, 24, 24]} />
                <meshBasicMaterial color={colour} depthTest={false} />
              </mesh>
              {selected === loc.id && (
                <mesh rotation={[Math.PI / 2, 0, 0]}>
                  <torusGeometry args={[0.14, 0.015, 8, 32]} />
                  <meshBasicMaterial color="#073B4C" depthTest={false} />
                </mesh>
              )}
              <Html distanceFactor={8} style={{ pointerEvents: "none" }}>
                <div className="marker-label">
                  {loc.name} <span className="num">{formatStress(v?.sigma_eq_mpa)}</span>
                </div>
              </Html>
            </group>
          );
        })}
        <OrbitControls makeDefault />
      </Canvas>
    </div>
  );
}

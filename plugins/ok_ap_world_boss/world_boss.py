"""Map markers for daily boss challenges. Tracking markers are not teleport destinations."""

from dataclasses import dataclass

from src.data.game_map import MapArea, Waypoint, map_catalog

# CN 35418184 world_filter_mark (markType 11, bossType 2) + worldmap_100/101.
# Marker ID, name, world X/Z, departure waypoint and planned initial climb in metres.
FLIGHT_TARGETS = {
    100000: (
        (1001010, "菜鸡", -253.17, -741.99, 1000001, 46),
        (1001011, "黄羽阿尔比", -641.51, -267.18, 1000011, 40),
        (1001012, "音霸蛙", 425.63, -471.77, 1000002, 18),
        (1001013, "晶晶萤", 203.61, -614.08, 1000012, 80),
        # The closer butterfly spawn is underneath a solid flower canopy.
        (1001014, "雷雷云", -498.761, 154.943, 1000003, 40),
        (1001015, "菇噜噜", -301.522, 584.089, 1000016, 30),
        (1001016, "炎晶甲", 618.2, -141.538, 1000014, 42),
        (1001017, "钻山蜥", 307.314, -139.681, 1000004, 80),
        (1001018, "星鳐", -89.97, 819.89, 1000017, 28),
        (1001019, "火岩卫", 424.71, 334.04, 1001001, 65),
    ),
    101000: (
        (1011005, "蓝羽西格尼", 19.61, 308.78, 1010004, 20),
        (1011006, "蓝晶刺", 508.53, -146.1, 1010012, 20),
        (1011007, "羊面悍狼", 659.14, 866.55, 1010010, 20),
        (1011008, "猎燃狂鲨", 303.4, 1475.53, 1010011, 20),
        (1011009, "利牙虎", 891.93, 1251.09, 1011001, 32),
        (1011010, "森境鹿", -312.97, -200.25, 1010008, 32),
        (1011011, "暗夜守望者", -138.52, 1313.14, 1010006, 44),
        (1011012, "环影猴", -358.58, 479.43, 1010007, 118),
    ),
}


@dataclass(frozen=True)
class BossTarget:
    area: MapArea
    marker: Waypoint
    departure: Waypoint
    climb: int = 0

    @property
    def xz(self):
        return self.area.projection.pixel_to_world(*self.marker.pixel)


def boss_targets():
    for area in map_catalog().values():
        for point in area.waypoints:
            # Mythical bosses remain available through area.waypoint() for travel.
            if point.category == "boss":
                yield BossTarget(area, point, point, 32 if point.id == 1001001 else 0)
        for key, name, x, z, departure, climb in FLIGHT_TARGETS.get(area.id, ()):
            pixel = area.projection.world_to_pixel(x, z)
            marker = Waypoint(key, name, "tracking_boss", pixel, area.scene_id, None)
            yield BossTarget(area, marker, area.waypoint(departure), climb)

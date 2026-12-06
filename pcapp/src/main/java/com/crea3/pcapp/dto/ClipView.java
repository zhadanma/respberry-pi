package com.crea3.pcapp.dto;

import com.crea3.pcapp.entity.ClipEntity;
import com.fasterxml.jackson.annotation.JsonProperty;

import java.time.LocalDateTime;

public record ClipView(
        @JsonProperty("id") Long id,
        @JsonProperty("alert_id") Long alertId,
        @JsonProperty("device_id") String deviceId,
        @JsonProperty("alert_type") String alertType,
        @JsonProperty("started_at") LocalDateTime startedAt,
        @JsonProperty("ended_at") LocalDateTime endedAt,
        @JsonProperty("frame_count") int frameCount,
        @JsonProperty("fps") double fps
) {
    public static ClipView from(ClipEntity entity) {
        return new ClipView(
                entity.getId(),
                entity.getAlertId(),
                entity.getDeviceId(),
                entity.getAlertType(),
                entity.getStartedAt(),
                entity.getEndedAt(),
                entity.getFrameCount(),
                entity.getFps()
        );
    }
}

package com.crea3.pcapp.web;

import com.crea3.pcapp.dto.ClipView;
import com.crea3.pcapp.entity.ClipEntity;
import com.crea3.pcapp.service.ClipService;
import org.springframework.http.CacheControl;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.io.IOException;
import java.time.Duration;
import java.util.List;

/** 事件片段列表与帧读取接口，供片段回放页面使用。 */
@RestController
@RequestMapping("/ui/clips")
public class ClipController {

    private final ClipService clipService;

    public ClipController(ClipService clipService) {
        this.clipService = clipService;
    }

    @GetMapping
    public List<ClipView> clips() {
        return clipService.recent().stream().map(ClipView::from).toList();
    }

    @GetMapping("/{id}/frames/{index}")
    public ResponseEntity<byte[]> frame(@PathVariable Long id, @PathVariable int index) {
        ClipEntity clip = clipService.find(id).orElse(null);
        if (clip == null) {
            return ResponseEntity.notFound().build();
        }
        try {
            byte[] data = clipService.readFrame(clip, index);
            return ResponseEntity.ok()
                    .contentType(MediaType.IMAGE_JPEG)
                    .cacheControl(CacheControl.maxAge(Duration.ofDays(1)).cachePublic())
                    .body(data);
        } catch (IllegalArgumentException exception) {
            return ResponseEntity.badRequest().build();
        } catch (IOException exception) {
            return ResponseEntity.internalServerError().build();
        }
    }
}

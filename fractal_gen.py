import numpy as np
from numba import njit, prange

@njit(parallel=True, fastmath=True)
def generate_julia_frame(width: int, height: int, frame_idx: int, max_iter: int = 64) -> np.ndarray:
    """Generates a unique RGB Julia set frame based on frame_idx."""
    frame = np.empty((height, width, 3), dtype=np.uint8)
    
    # Evolve the complex constant smoothly per frame
    angle = frame_idx * 0.015
    c_real = -0.7 + 0.08 * np.cos(angle)
    c_imag = 0.27015 + 0.08 * np.sin(angle)
    
    scale_x = 3.2 / width
    scale_y = 1.8 / height
    
    for y in prange(height):
        zy0 = (y - height * 0.5) * scale_y
        for x in range(width):
            zx = (x - width * 0.5) * scale_x
            zy = zy0
            
            i = 0
            while zx * zx + zy * zy < 4.0 and i < max_iter:
                tmp = zx * zx - zy * zy + c_real
                zy = 2.0 * zx * zy + c_imag
                zx = tmp
                i += 1
                
            # Map iteration count to vibrant RGB colors
            t = (i * 255) // max_iter
            frame[y, x, 0] = (t * 3 + frame_idx) & 0xFF
            frame[y, x, 1] = (t * 7 + frame_idx * 2) & 0xFF
            frame[y, x, 2] = (t * 11 + frame_idx * 3) & 0xFF
            
    return frame

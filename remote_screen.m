#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>
#import <IOKit/ps/IOPowerSources.h>
#import <IOKit/ps/IOPSKeys.h>

// WindowServer exposes these classes at runtime without public SDK headers.
@interface NSObject (PQMDisplay)
- (id)initWithWidth:(uint32_t)w height:(uint32_t)h refreshRate:(double)fps;
- (id)initWithDescriptor:(id)d;
- (BOOL)applySettings:(id)s;
- (void)setSizeInMillimeters:(CGSize)sz;
- (void)setQueue:(dispatch_queue_t)queue;
- (CGDirectDisplayID)displayID;
@end

static BOOL onAC(void) {
    CFTypeRef info = IOPSCopyPowerSourcesInfo();
    if (!info) return NO;
    CFStringRef source = IOPSGetProvidingPowerSourceType(info);
    BOOL powered = source && CFEqual(source, CFSTR(kIOPSACPowerValue));
    CFRelease(info);
    return powered;
}

static id createDisplay(void) {
    id desc = [NSClassFromString(@"CGVirtualDisplayDescriptor") new];
    [desc setValuesForKeysWithDictionary:@{
        @"name": @"PQM Remote", @"maxPixelsWide": @1600, @"maxPixelsHigh": @900,
        @"vendorID": @61166, @"productID": @2044, @"serialNum": @17401
    }];
    [desc setSizeInMillimeters:CGSizeMake(360,202)];
    [desc setQueue:dispatch_get_main_queue()];
    id display = [[NSClassFromString(@"CGVirtualDisplay") alloc] initWithDescriptor:desc];
    id mode = [[NSClassFromString(@"CGVirtualDisplayMode") alloc]
               initWithWidth:1600 height:900 refreshRate:60.0];
    if (!mode || !display) return nil;
    id config = [NSClassFromString(@"CGVirtualDisplaySettings") new];
    [config setValue:@[mode] forKey:@"modes"];
    if (![display applySettings:config]) return nil;
    NSLog(@"Display %u online", [display displayID]);
    return display;
}

int main(void) {
    @autoreleasepool {
        id display = nil;
        for (;;) {
            @autoreleasepool {
                if (!onAC()) {
                    display = nil;
                } else if (!display || !CGDisplayIsOnline([display displayID])) {
                    display = createDisplay();
                    if (!display) return 1;
                }
                [[NSRunLoop mainRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:15]];
            }
        }
    }
}
